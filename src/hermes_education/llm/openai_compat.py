"""Cliente para APIs compatíveis com OpenAI (OpenAI, OpenRouter, LM Studio, vLLM, ...)."""

from __future__ import annotations

from typing import Any

from ..errors import LLMError
from .http import HTTPStatusError, request_json


class OpenAICompatClient:
    name = "openai"

    def __init__(
        self,
        model: str,
        base_url: str = "https://api.openai.com",
        api_key: str = "",
        *,
        timeout: float = 600.0,
    ):
        self.model = model
        self.base_url = (base_url or "https://api.openai.com").rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    @property
    def _endpoint(self) -> str:
        root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
        return f"{root}/v1/chat/completions"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        stage: str | None = None,
    ) -> str:
        base = {"model": self.model, "messages": messages, "temperature": temperature}
        formats: list[dict[str, Any] | None] = []
        if schema is not None:
            formats.append({"type": "json_schema", "json_schema": {"name": stage or "output", "schema": schema}})
        formats += [{"type": "json_object"}, None]

        last_error: Exception | None = None
        for response_format in formats:
            payload = dict(base)
            if response_format is not None:
                payload["response_format"] = response_format
            try:
                data = request_json(self._endpoint, payload, headers=self._headers(), timeout=self.timeout)
            except HTTPStatusError as exc:
                if exc.status in (400, 404, 422):  # servidor sem suporte a esse response_format
                    last_error = exc
                    continue
                raise
            try:
                return data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMError(f"Resposta inesperada da API: {str(data)[:200]}") from exc
        raise LLMError(f"O servidor recusou todos os formatos de resposta: {last_error}")

    def health(self) -> dict[str, Any]:
        root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
        data = request_json(f"{root}/v1/models", headers=self._headers(), timeout=15)
        ids = [m.get("id", "") for m in data.get("data", [])]
        return {"reachable": True, "models": ids, "model_available": (self.model in ids) if ids else True}
