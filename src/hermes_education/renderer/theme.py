"""Identidade visual: cores por papel semântico, tamanhos e tempos mínimos de leitura.

A paleta fica aqui (e não nos prompts nem no JSON): o modelo só diz *o papel* de cada
elemento (dado, mudança, erro comum, resposta); o renderer decide como isso aparece.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    background: str = "#0F172A"
    # papéis semânticos (contraste alto sobre o fundo escuro)
    given: str = "#5EC8F2"          # dado do enunciado
    change: str = "#FFD166"         # o que está sendo transformado agora
    common_error: str = "#FF7B7B"   # erro comum
    answer: str = "#6EE7A8"         # resposta final
    neutral: str = "#E5E7EB"        # texto de apoio
    muted: str = "#94A3B8"          # enunciado fixo, legendas, linhas auxiliares
    grid: str = "#334155"
    # tamanhos de fonte (pontos do Manim)
    context_font: int = 22
    title_font: int = 30
    caption_font: int = 24
    text_font: int = 34
    math_font: int = 52
    small_font: int = 22
    # tempos (segundos)
    min_action: float = 0.4
    max_action: float = 4.0
    seconds_per_char: float = 0.045
    min_step_wait: float = 1.2
    max_step_wait: float = 6.0

    def color(self, role: str | None) -> str:
        return getattr(self, role, self.neutral) if role in ("given", "change", "common_error", "answer", "neutral") else self.neutral


THEME = Theme()
ROLES = ("given", "change", "common_error", "answer", "neutral")
