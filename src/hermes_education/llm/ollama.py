"""Cliente do Ollama (``/api/chat``) com saída estruturada por JSON Schema."""

from __future__ import annotations

from typing import Any

from ..errors import LLMError
from .http import request_json


class OllamaClient:
    name = "ollama"

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434",
        *,
        timeout: float = 600.0,
        num_ctx: int = 16384,
        think: bool = False,
    ):
        self.model = model
        self.base_url = (base_url or "http://localhost:11434").rstrip("/")
        self.timeout = timeout
        self.num_ctx = num_ctx
        self.think = think

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        stage: str | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": self.think,
            "options": {"temperature": temperature, "num_ctx": self.num_ctx},
        }
        payload["format"] = schema if schema is not None else "json"
        data = request_json(f"{self.base_url}/api/chat", payload, timeout=self.timeout)
        try:
            return data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise LLMError(f"Resposta inesperada do Ollama: {str(data)[:200]}") from exc

    def health(self) -> dict[str, Any]:
        data = request_json(f"{self.base_url}/api/tags", timeout=10)
        installed = [m.get("name", "") for m in data.get("models", [])]
        wanted = self.model if ":" in self.model else f"{self.model}:latest"
        return {"reachable": True, "models": installed, "model_available": wanted in installed}
