"""Interface mínima de um modelo de linguagem."""

from __future__ import annotations

from typing import Any, Protocol


class LLMClient(Protocol):
    """Um cliente conversa por mensagens e devolve texto (esperado: um objeto JSON)."""

    name: str
    model: str

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        stage: str | None = None,
    ) -> str: ...

    def health(self) -> dict[str, Any]: ...
