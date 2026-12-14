"""Exceções do projeto (todas herdam de HermesEducationError)."""

from __future__ import annotations


class HermesEducationError(Exception):
    """Base de todas as falhas esperadas do pipeline."""


class SafeMathError(HermesEducationError, ValueError):
    """Expressão matemática inválida ou não permitida."""


class SpecError(HermesEducationError, ValueError):
    """AnimationSpec inválida (schema ou semântica)."""


class LLMError(HermesEducationError):
    """Falha ao falar com o modelo de linguagem."""


class StageError(HermesEducationError):
    """Uma etapa do pipeline não conseguiu produzir um artefato válido."""

    def __init__(self, stage: str, message: str, errors: list[str] | None = None):
        super().__init__(f"[{stage}] {message}")
        self.stage = stage
        self.errors = errors or []


class RenderError(HermesEducationError):
    """O Manim falhou ao renderizar."""
