"""Visuais sugeridos pelo modelo (``visual.kind`` + ``params``): validação e composição.

O modelo nunca escolhe nomes de classes do Manim: ele só escolhe um destes tipos, com
parâmetros simples. O código valida os parâmetros e gera os elementos do AnimationSpec.
"""

from __future__ import annotations

import math
from typing import Any

from ..errors import SafeMathError
from ..safe_math import sample_range, to_callable

KINDS = ("function_graph", "unit_square_grid", "number_line", "bar_chart", "inclined_plane")
FORCES = ("peso", "normal", "atrito", "componentes")
MAX_POINTS = 5


def nice_step(span: float, target_ticks: int = 6) -> float:
    if span <= 0 or not math.isfinite(span):
        return 1.0
    raw = span / target_ticks
    magnitude = 10 ** math.floor(math.log10(raw))
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * magnitude:
            return factor * magnitude
    return 10 * magnitude


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _range(value: Any, length: int, name: str, errors: list[str]) -> list[float] | None:
    if not isinstance(value, list) or len(value) != length or not all(_is_num(v) for v in value):
        errors.append(f"{name} deve ser uma lista de {length} números.")
        return None
    return [float(v) for v in value]


def validate_visual(kind: str, params: dict[str, Any] | None) -> list[str]:
    """Erros de um ``visual`` (lista vazia = válido)."""
    params = params or {}
    errors: list[str] = []
    if kind not in KINDS:
        return [f"visual.kind desconhecido: {kind!r}. Use um de {list(KINDS)}."]

    if kind == "function_graph":
        expr = params.get("expression")
        x_range = _range(params.get("x_range"), 2, "params.x_range", errors)
        if not isinstance(expr, str):
            errors.append("params.expression (texto, variável x) é obrigatório.")
        elif x_range:
            if x_range[0] >= x_range[1]:
                errors.append("params.x_range precisa ter mínimo < máximo.")
            else:
                try:
                    sample_range(to_callable(expr), x_range[0], x_range[1])
                except SafeMathError as exc:
                    errors.append(f"params.expression inválida: {exc}")
        if params.get("y_range") is not None:
            y_range = _range(params["y_range"], 2, "params.y_range", errors)
            if y_range and y_range[0] >= y_range[1]:
                errors.append("params.y_range precisa ter mínimo < máximo.")
        points = params.get("points") or []
        if not isinstance(points, list) or len(points) > MAX_POINTS:
            errors.append(f"params.points deve ser uma lista de até {MAX_POINTS} pontos.")
        else:
            for i, point in enumerate(points):
                if not (isinstance(point, dict) and _is_num(point.get("x")) and _is_num(point.get("y"))):
                    errors.append(f"params.points[{i}] precisa de x e y numéricos.")

    elif kind == "unit_square_grid":
        n = params.get("n", 10)
        if not (isinstance(n, int) and not isinstance(n, bool) and 2 <= n <= 10):
            errors.append("params.n deve ser um inteiro entre 2 e 10.")

    elif kind == "number_line":
        rng = _range(params.get("range"), 3, "params.range", errors)
        if rng and (rng[0] >= rng[1] or rng[2] <= 0):
            errors.append("params.range = [mín, máx, passo] com mín < máx e passo > 0.")
        marks = params.get("marks") or []
        if not isinstance(marks, list) or len(marks) > 6:
            errors.append("params.marks deve ter no máximo 6 itens.")
        else:
            for i, mark in enumerate(marks):
                if not (isinstance(mark, dict) and _is_num(mark.get("value"))):
                    errors.append(f"params.marks[{i}] precisa de value numérico.")

    elif kind == "bar_chart":
        labels, values = params.get("labels"), params.get("values")
        if not (isinstance(labels, list) and isinstance(values, list) and 2 <= len(labels) <= 6 and len(labels) == len(values)):
            errors.append("params.labels e params.values devem ter o mesmo tamanho (2 a 6).")
        elif not all(_is_num(v) and v >= 0 for v in values) or max(values) <= 0:
            errors.append("params.values deve conter números não negativos (pelo menos um positivo).")
        hi = params.get("highlight_index")
        if hi is not None and not (isinstance(hi, int) and isinstance(labels, list) and 0 <= hi < len(labels)):
            errors.append("params.highlight_index fora do intervalo.")

    elif kind == "inclined_plane":
        angle = params.get("angle_deg")
        if not (_is_num(angle) and 5 <= angle <= 75):
            errors.append("params.angle_deg deve estar entre 5 e 75.")
        forces = params.get("forces", ["peso", "normal"])
        if not (isinstance(forces, list) and all(f in FORCES for f in forces)):
            errors.append(f"params.forces deve usar apenas {list(FORCES)}.")
    return errors


def compose_visual(kind: str, params: dict[str, Any] | None, prefix: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Elementos e ações do AnimationSpec para um visual já validado."""
    params = dict(params or {})

    def element(suffix: str, type_: str, **kw: Any) -> dict[str, Any]:
        base = {"id": f"{prefix}-{suffix}", "type": type_, "content": None, "latex": None,
                "label": None, "coordinates": None, "data": None, "role": "neutral"}
        base.update(kw)
        return base

    if kind == "function_graph":
        x0, x1 = (float(v) for v in params["x_range"])
        fn = to_callable(params["expression"])
        if params.get("y_range"):
            y0, y1 = (float(v) for v in params["y_range"])
        else:
            lo, hi = sample_range(fn, x0, x1)
            pad = (hi - lo) * 0.1 or 1.0
            y0, y1 = lo - pad, hi + pad
        for point in params.get("points") or []:
            y0, y1 = min(y0, float(point["y"]) - 0.5), max(y1, float(point["y"]) + 0.5)
        axes = element("axes", "axes", data={
            "x_range": [x0, x1, nice_step(x1 - x0)], "y_range": [y0, y1, nice_step(y1 - y0)],
            "x_label": params.get("x_label") or "x", "y_label": params.get("y_label") or "y"})
        graph = element("graph", "function_graph", content=params["expression"], role="given",
                        label=params.get("y_label") if params.get("y_label") not in (None, "y") else None,
                        data={"x_range": [x0, x1]})
        elements = [axes, graph]
        actions = [
            {"action": "create", "target_ids": [axes["id"]], "duration_seconds": 1.5,
             "explanation": "Plano cartesiano para enxergar a função."},
            {"action": "plot", "target_ids": [graph["id"]], "duration_seconds": 2.0,
             "explanation": "Gráfico da função."},
        ]
        for i, point in enumerate(params.get("points") or []):
            pt = element(f"pt{i}", "point", coordinates=[float(point["x"]), float(point["y"])],
                         label=point.get("label"), role="answer")
            elements.append(pt)
            actions.append({"action": "mark", "target_ids": [pt["id"]], "duration_seconds": 1.0,
                            "explanation": point.get("label") or "Ponto destacado."})
        return elements, actions

    template_element = element("diagram", "diagram", data={"template": kind, "params": params}, role="neutral")
    return [template_element], [{"action": "build", "target_ids": [template_element["id"]], "duration_seconds": 2.5,
                                 "explanation": None}]
