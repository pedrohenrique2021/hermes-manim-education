"""Cliente de gravações: devolve respostas prontas por etapa (testes, demo e CI sem LLM)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..errors import LLMError


class ReplayClient:
    name = "replay"

    def __init__(self, responses: dict[str, Any], model: str = "replay"):
        self.model = model
        self._responses: dict[str, list[str]] = {}
        for stage, value in responses.items():
            items = value if isinstance(value, list) else [value]
            self._responses[stage] = [v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for v in items]
        self.calls: list[dict[str, Any]] = []

    @classmethod
    def from_dir(cls, directory: str | Path) -> "ReplayClient":
        """Lê ``analysis.json`` e ``solution.json`` de uma pasta."""
        base = Path(directory)
        responses: dict[str, Any] = {}
        for stage in ("analysis", "solution"):
            path = base / f"{stage}.json"
            if path.exists():
                responses[stage] = path.read_text(encoding="utf-8")
        if not responses:
            raise LLMError(f"Nenhuma gravação (analysis.json/solution.json) em {base}.")
        return cls(responses)

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        stage: str | None = None,
    ) -> str:
        self.calls.append({"stage": stage, "messages": messages, "schema": schema})
        queue = self._responses.get(stage or "")
        if not queue:
            raise LLMError(f"Sem gravação para a etapa {stage!r}.")
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def health(self) -> dict[str, Any]:
        return {"reachable": True, "models": ["replay"], "model_available": True}
