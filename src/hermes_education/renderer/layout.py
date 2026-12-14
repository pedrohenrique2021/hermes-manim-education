"""Regiões fixas do quadro 16:9 e utilitários de encaixe/verificação."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Quadro padrão do Manim em 16:9: largura 14.222 e altura 8.0 (centro em 0,0).
FRAME_W, FRAME_H = 14.2222, 8.0
SAFE_X, SAFE_Y = 6.9, 3.8       # nada importante pode passar disso
EPS = 1e-3


@dataclass(frozen=True)
class Box:
    x0: float
    x1: float
    y0: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)


CONTEXT = Box(-6.75, 6.75, 2.72, 3.72)     # enunciado resumido (fixo)
TITLE = Box(-6.75, 6.75, 2.0, 2.58)        # título do passo
MAIN = Box(-6.75, 6.75, -2.55, 1.85)       # fórmulas, gráficos e diagramas
CAPTION = Box(-6.75, 6.75, -3.72, -2.7)    # o "porquê" (legenda)
VISUAL_WITH_TEXT = Box(-6.75, 1.15, MAIN.y0, MAIN.y1)
TEXT_WITH_VISUAL = Box(1.45, 6.75, MAIN.y0, MAIN.y1)


def bbox(mob: Any) -> tuple[float, float, float, float]:
    """(x0, x1, y0, y1) de um mobject do Manim."""
    return (float(mob.get_left()[0]), float(mob.get_right()[0]), float(mob.get_bottom()[1]), float(mob.get_top()[1]))


def fit(mob: Any, box: Box, *, max_scale: float = 1.0) -> float:
    """Reduz (nunca amplia além de ``max_scale``) e centraliza ``mob`` em ``box``. Devolve o fator aplicado."""
    width, height = max(mob.width, 1e-6), max(mob.height, 1e-6)
    factor = min(box.width / width, box.height / height, max_scale)
    if abs(factor - 1.0) > 1e-9:
        mob.scale(factor)
    mob.move_to([box.center[0], box.center[1], 0])
    return factor


def inside_frame(mob: Any) -> bool:
    x0, x1, y0, y1 = bbox(mob)
    return x0 >= -SAFE_X - EPS and x1 <= SAFE_X + EPS and y0 >= -SAFE_Y - EPS and y1 <= SAFE_Y + EPS


def overlap_area(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    dx = min(a[1], b[1]) - max(a[0], b[0])
    dy = min(a[3], b[3]) - max(a[2], b[2])
    return dx * dy if dx > 0 and dy > 0 else 0.0
