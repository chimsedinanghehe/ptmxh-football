from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

from openai import OpenAI

from football_kg.api.schemas import ChatRequest, ChatResponse, ChatTurn
from football_kg.chat.errors import ChatNotConfiguredError, ChatProviderError
from football_kg.chat.handlers import ChatContext, dispatch
from football_kg.chat.neo4j_repository import Neo4jChatRepository
from football_kg.chat.planner import PlannedTurn, next_state, plan_turn, planner_prompt
from football_kg.chat.understanding import (
    QuestionPlan,
    classifier_input,
    deterministic_plan,
    parse_classification,
    plan_from_semantic,
    understand_question,
)
from football_kg.config import ChatProviderSection, ChatSettings, load_chat_settings


LOGGER = logging.getLogger(__name__)
__all__ = ["ChatNotConfiguredError", "ChatProviderError", "ChatService"]


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _llm_logger() -> logging.Logger:
    """Mỗi lần gọi model ghi câu hỏi và nguyên văn phản hồi vào outputs/logs/llm.log.

    Xem trực tiếp: Get-Content outputs/logs/llm.log -Wait -Encoding utf8
    Đổi file bằng CHAT_LLM_LOG=<đường dẫn>; CHAT_LLM_LOG rỗng thì tắt.
    """
    logger = logging.getLogger("football_kg.chat.llm")
    if not logger.handlers:
        logger.propagate = False
        logger.setLevel(logging.INFO)
        path = os.getenv("CHAT_LLM_LOG", str(PROJECT_ROOT / "outputs/logs/llm.log"))
        if not path:
            logger.addHandler(logging.NullHandler())
            return logger
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        logger.addHandler(handler)
    return logger


def _log_llm_call(model: str, user_input: str, output: str, started: float) -> None:
    try:
        request = json.loads(user_input)
        question = request["question"]
        kind = "planner" if "previous" in request else "classifier"
        if "previous_attempt" in request:
            kind += "-retry"
    except (ValueError, TypeError, KeyError):
        found = re.search(r"LATEST QUESTION:\n(.*?)\n\n", user_input, re.S)
        question = found[1] if found else user_input[:200]
        kind = "writer"
    answer = output.replace("\n", "\n     ")
    _llm_logger().info(
        "%s %s %.2fs\n  Q: %s\n  A: %s\n",
        kind, model, time.perf_counter() - started, question, answer,
    )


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
        self.planner_prompt = planner_prompt(_read_prompt(generation.planner_prompt_path))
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

    def _generate(
        self, instructions: str, user_input: str, max_tokens: int, schema: dict | None = None,
    ) -> str:
        """``schema``: JSON schema ép output (chỉ chat_completions; Ollama/OpenAI hỗ trợ)."""
        started = time.perf_counter()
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
                if schema is not None:
                    options["response_format"] = {
                        "type": "json_schema", "json_schema": {"name": "plan", "schema": schema},
                    }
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
            _log_llm_call(self.model, user_input, f"<lỗi> {exc}", started)
            raise ChatProviderError(f"Không thể nhận câu trả lời từ model: {exc}") from exc

        _log_llm_call(self.model, user_input, answer or "<rỗng>", started)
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
        if generation.planner == "llm_first":
            return self.plan_llm_first(payload, repo, history).plan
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
                semantic = parse_classification(raw)
                return plan_from_semantic(semantic, payload, index, settings, history)
            except (ChatNotConfiguredError, ChatProviderError, ValueError) as exc:
                LOGGER.warning("Chat semantic classifier unavailable (%s)", type(exc).__name__)
        return understand_question(payload, index, settings, history)

    def plan_llm_first(
        self,
        payload: ChatRequest,
        repo: Neo4jChatRepository,
        history: list[ChatTurn],
    ) -> PlannedTurn:
        """Fast-path tất định (đã đo, độ chính xác cao) rồi planner LLM có ép schema."""
        index = repo.entity_name_index
        settings = self.settings.retrieval
        if plan := deterministic_plan(payload, index, settings, history):
            return PlannedTurn(plan, None, 0)
        return plan_turn(
            self._generate, self.planner_prompt, payload, history, index, settings,
            log=_llm_logger().info,
        )

    def answer(
        self,
        payload: ChatRequest,
        repo: Neo4jChatRepository,
    ) -> ChatResponse:
        limit = self.settings.generation.history_limit
        history = payload.history[-limit:] if limit else []
        if self.settings.generation.planner == "llm_first":
            planned = self.plan_llm_first(payload, repo, history)
            response = dispatch(self._context(payload, planned.plan, repo, history))
            response.state = next_state(planned, response.state.results if response.state else [])
            return response
        return dispatch(self._context(payload, self.plan(payload, repo, history), repo, history))

    def _context(
        self, payload: ChatRequest, plan: QuestionPlan, repo: Neo4jChatRepository, history: list[ChatTurn],
    ) -> ChatContext:
        return ChatContext(
            payload=payload,
            plan=plan,
            repo=repo,
            history=history,
            settings=self.settings,
            provider=self.provider,
            model=self.model,
            system_prompt=self.system_prompt,
            generate=self._generate,
        )


def _read_prompt(path: Path) -> str:
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.read_text(encoding="utf-8").strip()
