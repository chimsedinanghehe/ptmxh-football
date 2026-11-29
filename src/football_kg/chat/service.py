from __future__ import annotations

import os
from typing import Any

from openai import OpenAI

from football_kg.api.repository import GraphRepository
from football_kg.api.schemas import ChatRequest, ChatResponse
from football_kg.chat.prompts import SYSTEM_PROMPT
from football_kg.chat.retrieval import retrieve_graph_context


class ChatNotConfiguredError(RuntimeError):
    """Raised when the product API has no model credential."""


class ChatProviderError(RuntimeError):
    """Raised when the configured model provider cannot complete a request."""


class ChatService:
    def __init__(
        self,
        client: Any | None = None,
        model: str | None = None,
        provider: str | None = None,
    ) -> None:
        self.provider = (provider or os.getenv("LLM_PROVIDER", "openai")).casefold()
        if self.provider == "google":
            default_model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        elif self.provider == "ollama":
            default_model = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
        elif self.provider == "openrouter":
            default_model = os.getenv(
                "OPENROUTER_MODEL", "google/gemma-3-4b-it"
            )
        elif self.provider == "9router":
            default_model = os.getenv("NINE_ROUTER_MODEL", "")
        else:
            default_model = os.getenv("OPENAI_MODEL", "gpt-6.2-astra")
        self.model = model or os.getenv("LLM_MODEL") or default_model
        self._client = client

    @property
    def parameter_count_b(self) -> float | None:
        raw = os.getenv("LLM_PARAMETER_COUNT_B", "").strip()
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
            return True
        if self.provider == "google":
            return bool(os.getenv("GEMINI_API_KEY"))
        if self.provider == "9router":
            return bool(os.getenv("NINE_ROUTER_API_KEY") and self.model)
        if self.provider == "ollama":
            return bool(self.model)
        if self.provider == "openrouter":
            return bool(os.getenv("OPENROUTER_API_KEY") and self.model)
        if self.provider == "openai":
            return bool(os.getenv("OPENAI_API_KEY"))
        return False

    def _client_or_raise(self) -> Any:
        if self._client is not None:
            return self._client
        if self.provider == "google":
            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                raise ChatNotConfiguredError("GEMINI_API_KEY chưa được cấu hình ở backend")
            from google import genai

            self._client = genai.Client(api_key=api_key)
            return self._client
        if self.provider == "9router":
            api_key = os.getenv("NINE_ROUTER_API_KEY")
            if not api_key:
                raise ChatNotConfiguredError(
                    "NINE_ROUTER_API_KEY chưa được cấu hình ở backend"
                )
            if not self.model:
                raise ChatNotConfiguredError(
                    "LLM_MODEL hoặc NINE_ROUTER_MODEL chưa được cấu hình"
                )
            base_url = os.getenv(
                "NINE_ROUTER_BASE_URL", "http://localhost:20128/v1"
            ).rstrip("/")
            self._client = OpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=30.0,
                max_retries=2,
            )
            return self._client
        if self.provider == "ollama":
            base_url = os.getenv(
                "OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1"
            ).rstrip("/")
            self._client = OpenAI(
                api_key="ollama",
                base_url=base_url,
                timeout=60.0,
                max_retries=1,
            )
            return self._client
        if self.provider == "openrouter":
            api_key = os.getenv("OPENROUTER_API_KEY")
            if not api_key:
                raise ChatNotConfiguredError(
                    "OPENROUTER_API_KEY chưa được cấu hình ở backend"
                )
            self._client = OpenAI(
                api_key=api_key,
                base_url=os.getenv(
                    "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
                ).rstrip("/"),
                timeout=60.0,
                max_retries=2,
            )
            return self._client
        if self.provider != "openai":
            raise ChatNotConfiguredError(f"LLM_PROVIDER không được hỗ trợ: {self.provider}")
        if not os.getenv("OPENAI_API_KEY"):
            raise ChatNotConfiguredError("OPENAI_API_KEY chưa được cấu hình ở backend")
        self._client = OpenAI(timeout=30.0, max_retries=2)
        return self._client

    def answer(self, payload: ChatRequest, repo: GraphRepository) -> ChatResponse:
        grounded = retrieve_graph_context(payload.message, repo)
        history = "\n".join(
            f"{turn.role.upper()}: {turn.content}" for turn in payload.history[-6:]
        )
        user_input = (
            f"CONVERSATION HISTORY:\n{history or '(empty)'}\n\n"
            f"LATEST QUESTION:\n{payload.message}\n\n"
            f"GRAPH CONTEXT:\n{grounded.text}"
        )
        try:
            client = self._client_or_raise()
            if self.provider == "google":
                response = client.interactions.create(
                    model=self.model,
                    input=f"SYSTEM INSTRUCTIONS:\n{SYSTEM_PROMPT}\n\n{user_input}",
                )
                answer = str(response.output_text or "").strip()
            elif self.provider in {"9router", "ollama", "openrouter"}:
                response = client.chat.completions.create(
                    model=self.model,
                    max_tokens=1200,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_input},
                    ],
                )
                answer = str(response.choices[0].message.content or "").strip()
            else:
                response = client.responses.create(
                    model=self.model,
                    instructions=SYSTEM_PROMPT,
                    input=user_input,
                )
                answer = str(response.output_text or "").strip()
        except ChatNotConfiguredError:
            raise
        except Exception as exc:
            raise ChatProviderError(f"Không thể nhận câu trả lời từ model: {exc}") from exc

        if not answer:
            raise ChatProviderError("Model trả về câu trả lời rỗng")
        is_grounded = bool(
            (grounded.fact_count and grounded.citations) or grounded.network_insights
        )
        return ChatResponse(
            answer=answer,
            snapshot_id=repo.snapshot_id,
            provider=self.provider,
            model=self.model,
            grounded=is_grounded,
            grounding_status="fully_grounded" if is_grounded else "insufficient_evidence",
            reasoning_type=grounded.reasoning_type,
            hops=min((path.hops for path in grounded.paths), default=0),
            entities=grounded.entities,
            citations=grounded.citations,
            paths=grounded.paths,
            network_insights=grounded.network_insights,
        )
