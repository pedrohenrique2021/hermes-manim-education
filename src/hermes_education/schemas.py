"""Acesso aos JSON Schemas empacotados e utilitários de validação."""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SCHEMA_DIR = Path(__file__).resolve().parent / "data" / "schemas"

NAMES = (
    "question-input", "question-analysis", "solution-draft", "solution-plan", "animation-spec",
)


def schema_path(name: str) -> Path:
    return SCHEMA_DIR / f"{name}.schema.json"


@lru_cache(maxsize=None)
def _load(name: str) -> dict[str, Any]:
    schema = json.loads(schema_path(name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return schema


def load_schema(name: str) -> dict[str, Any]:
    """Cópia do schema ``name`` (seguro para modificar)."""
    return copy.deepcopy(_load(name))


def validate(name: str, artifact: Any) -> list[str]:
    """Erros legíveis do artefato contra o schema; lista vazia = válido."""
    validator = Draft202012Validator(_load(name))
    errors = sorted(validator.iter_errors(artifact), key=lambda e: list(map(str, e.absolute_path)))
    out = []
    for e in errors:
        location = ".".join(map(str, e.absolute_path)) or "$"
        out.append(f"{location}: {e.message}")
    return out


def derive_llm_schema(name: str, drop: tuple[str, ...]) -> dict[str, Any]:
    """Schema que o LLM deve seguir: remove campos preenchidos pelo código."""
    schema = load_schema(name)
    for key in drop:
        schema["properties"].pop(key, None)
    schema["required"] = [k for k in schema.get("required", []) if k not in drop]
    return schema


def validate_with(schema: dict[str, Any], artifact: Any) -> list[str]:
    """Como ``validate``, mas contra um schema já carregado (por ex. o derivado para o LLM)."""
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(artifact), key=lambda e: list(map(str, e.absolute_path)))
    out = []
    for e in errors:
        location = ".".join(map(str, e.absolute_path)) or "$"
        out.append(f"{location}: {e.message}")
    return out
