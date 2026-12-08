from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from openai import OpenAI

from football_kg.api.schemas import ChatRequest, ChatResponse, ChatTurn
from football_kg.chat.errors import ChatNotConfiguredError, ChatProviderError
from football_kg.chat.handlers import ChatContext, dispatch
from football_kg.chat.neo4j_repository import Neo4jChatRepository
from football_kg.chat.understanding import (
    QuestionPlan,
    SemanticClassification,
    classifier_input,
    deterministic_plan,
    plan_from_semantic,
    understand_question,
)
from football_kg.config import ChatProviderSection, ChatSettings, load_chat_settings


LOGGER = logging.getLogger(__name__)
__all__ = ["ChatNotConfiguredError", "ChatProviderError", "ChatService"]


PROJECT_ROOT = Path(__file__).resolve().parents[3]


class ChatService:
    def __init__(
        self,
        client: Any | None = None,
        model: str | None = None,
        provider: str | None = None,
        settings: ChatSettings | None = None,
    ) -> None:
        self.settings = settings or load_chat_settings()
        provider_env = self.settings.runtime.provider_env
        self.provider = (provider or os.getenv(provider_env, "")).casefold()
        self.provider_settings = self.settings.providers.get(self.provider)
        configured_model = os.getenv(self.settings.runtime.model_env)
        provider_model = (
            os.getenv(self.provider_settings.model_env)
            if self.provider_settings is not None
            else None
        )
        default_model = (
            self.provider_settings.default_model
            if self.provider_settings is not None
            else ""
        )
        self.model = model or configured_model or provider_model or default_model
        generation = self.settings.generation
        self.system_prompt = _read_prompt(generation.prompt_path)
        # Prompt classifier viết mỗi câu một dòng cho dễ sửa; ghép lại thành một dòng.
        self.classifier_prompt = " ".join(
            line.strip()
            for line in _read_prompt(generation.classifier_prompt_path).splitlines()
            if line.strip()
        )
        self._client = client

    @property
    def parameter_count_b(self) -> float | None:
        raw = os.getenv(self.settings.runtime.parameter_count_env, "").strip()
        try:
            return float(raw) if raw else None
        except ValueError:
            return None

    @property
    def meets_9b_requirement(self) -> bool:
        return self.parameter_count_b is not None and self.parameter_count_b <= 9.0

    @property
    def configured(self) -> bool:
        if self._client is not None:
            return bool(self.provider_settings and self.model)
        config = self.provider_settings
        if config is None or not self.model:
            return False
        return not config.api_key_env or bool(os.getenv(config.api_key_env))

    def _provider_config_or_raise(self) -> ChatProviderSection:
        config = self.provider_settings
        if config is None:
            raise ChatNotConfiguredError(
                f"Provider '{self.provider or '(empty)'}' chưa có trong config/chat.yaml"
            )
        if not self.model:
            raise ChatNotConfiguredError("Model chatbot chưa được cấu hình")
        return config

    def _client_or_raise(self) -> Any:
        config = self._provider_config_or_raise()
        if self._client is not None:
            return self._client
        api_key = os.getenv(config.api_key_env) if config.api_key_env else self.provider
        if config.api_key_env and not api_key:
            raise ChatNotConfiguredError(
                f"{config.api_key_env} chưa được cấu hình ở backend"
            )
        if config.api_style == "google":
            from google import genai

            self._client = genai.Client(api_key=api_key)
            return self._client

        base_url = os.getenv(config.base_url_env) if config.base_url_env else None
        base_url = (base_url or config.default_base_url or "").rstrip("/") or None
        client_options: dict[str, Any] = {
            "api_key": api_key,
            "timeout": config.timeout_seconds,
            "max_retries": config.max_retries,
        }
        if base_url:
            client_options["base_url"] = base_url
        self._client = OpenAI(**client_options)
        return self._client

    def _generate(self, instructions: str, user_input: str, max_tokens: int) -> str:
        try:
            client = self._client_or_raise()
            config = self._provider_config_or_raise()
            if config.api_style == "google":
                response = client.interactions.create(
                    model=self.model,
                    input=f"SYSTEM INSTRUCTIONS:\n{instructions}\n\n{user_input}",
                )
                answer = str(response.output_text or "").strip()
            elif config.api_style == "chat_completions":
                minimum_tokens = config.min_completion_tokens_by_model.get(self.model, 0)
                # Tất định: cùng câu hỏi phải cho cùng kế hoạch và câu trả lời.
                options: dict[str, Any] = {"temperature": 0}
                if effort := config.reasoning_effort_by_model.get(self.model):
                    options["reasoning_effort"] = effort
                response = client.chat.completions.create(
                    model=self.model,
                    max_tokens=max(max_tokens, minimum_tokens),
                    messages=[
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": user_input},
                    ],
                    **options,
                )
                answer = str(response.choices[0].message.content or "").strip()
            else:
                response = client.responses.create(
                    model=self.model,
                    instructions=instructions,
                    input=user_input,
                    max_output_tokens=max_tokens,
                )
                answer = str(response.output_text or "").strip()
        except ChatNotConfiguredError:
            raise
        except Exception as exc:
            raise ChatProviderError(f"Không thể nhận câu trả lời từ model: {exc}") from exc

        if not answer:
            raise ChatProviderError("Model trả về câu trả lời rỗng")
        return answer

    def plan(
        self,
        payload: ChatRequest,
        repo: Neo4jChatRepository,
        history: list[ChatTurn],
    ) -> QuestionPlan:
        """Hiểu câu hỏi: rule tất định → LLM classifier → rule-based dự phòng."""
        generation = self.settings.generation
        settings = self.settings.retrieval
        index = repo.entity_name_index
        if generation.classifier_mode == "when_ambiguous":
            plan = deterministic_plan(payload, index, settings, history)
            if plan is not None:
                return plan
        if generation.semantic_classifier_enabled:
            try:
                raw = self._generate(
                    self.classifier_prompt,
                    classifier_input(payload.message, settings, history),
                    256,
                )
                json_text = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", raw, flags=re.IGNORECASE)
                # Model nhỏ hay ghi "seasons": null cho trường không dùng; null nghĩa là bỏ trống.
                fields = json.loads(json_text)
                if not isinstance(fields, dict):
                    raise ValueError("Classifier output is not a JSON object")
                semantic = SemanticClassification.model_validate(
                    {key: value for key, value in fields.items() if value is not None},
                )
                return plan_from_semantic(semantic, payload, index, settings, history)
            except (ChatNotConfiguredError, ChatProviderError, ValueError) as exc:
                LOGGER.warning("Chat semantic classifier unavailable (%s)", type(exc).__name__)
        return understand_question(payload, index, settings, history)

    def answer(
        self,
        payload: ChatRequest,
        repo: Neo4jChatRepository,
    ) -> ChatResponse:
        limit = self.settings.generation.history_limit
        history = payload.history[-limit:] if limit else []
        return dispatch(ChatContext(
            payload=payload,
            plan=self.plan(payload, repo, history),
            repo=repo,
            history=history,
            settings=self.settings,
            provider=self.provider,
            model=self.model,
            system_prompt=self.system_prompt,
            generate=self._generate,
        ))


def _read_prompt(path: Path) -> str:
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.read_text(encoding="utf-8").strip()
