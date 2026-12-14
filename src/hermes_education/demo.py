"""Demonstrações empacotadas: questões originais com respostas gravadas de um LLM (sem precisar de modelo)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import HermesEducationError
from .llm.replay import ReplayClient
from .pipeline.runner import PipelineOptions, PipelineResult, run_pipeline

DEMO_DIR = Path(__file__).resolve().parent / "data" / "demo"


def list_demos() -> list[str]:
    return sorted(p.name for p in DEMO_DIR.iterdir() if (p / "question.json").exists())


def load_demo(name: str) -> dict[str, Any]:
    path = DEMO_DIR / name / "question.json"
    if not path.exists():
        raise HermesEducationError(f"Demo desconhecida: {name!r}. Disponíveis: {', '.join(list_demos())}")
    return json.loads(path.read_text(encoding="utf-8"))


def run_demo(name: str, options: PipelineOptions) -> PipelineResult:
    question = load_demo(name)
    client = ReplayClient.from_dir(DEMO_DIR / name)
    return run_pipeline(
        question["statement"], client, options,
        question_id=question.get("question_id"), subject=question.get("subject"),
        official_answer=question.get("official_answer"),
        source={"institution": None, "exam": "Questão original (demonstração)", "year": None, "phase": None,
                "question_number": None, "url": None, "license": "MIT (conteúdo original deste projeto)"},
    )
