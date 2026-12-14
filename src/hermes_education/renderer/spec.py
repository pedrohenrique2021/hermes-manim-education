"""Validação do AnimationSpec: schema + regras semânticas (allowlist, referências, segurança).

Nada do JSON é executado: tipos e ações vêm de uma allowlist e as expressões passam
pelo avaliador seguro (``safe_math``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..errors import SafeMathError, SpecError
from ..pipeline.visual_hints import validate_visual
from ..safe_math import sample_range, to_callable, validate_latex
from ..schemas import validate

MAX_STEPS = 12
MAX_ELEMENTS_PER_STEP = 14
MAX_TEXT = 400

TEXTUAL = {"text", "math"}
SPATIAL = {"axes", "function_graph", "point", "line", "segment", "vector", "circle", "polygon", "brace", "table", "diagram"}
TEMPLATES = ("unit_square_grid", "number_line", "bar_chart", "inclined_plane")

ACTION_TARGET_TYPES: dict[str, set[str] | None] = {
    "write": TEXTUAL, "fade_in": None, "fade_out": None, "create": None, "indicate": None,
    "circumscribe": None, "move_to": None, "plot": {"function_graph"}, "mark": {"point"},
    "build": {"diagram"}, "transform": None, "wait": None,
}


def _is_pair(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and len(value) >= 2 and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in value[:2])


def _check_element(el: dict[str, Any], step_elements: dict[str, dict[str, Any]], seen_axes: bool) -> list[str]:
    errors: list[str] = []
    eid, kind = el["id"], el["type"]
    data = el.get("data") or {}
    where = f"elemento {eid!r} ({kind})"

    if kind == "text":
        text = el.get("content")
        if not text or not str(text).strip():
            errors.append(f"{where}: content vazio.")
        elif len(text) > MAX_TEXT:
            errors.append(f"{where}: texto longo demais (máximo {MAX_TEXT}).")
    elif kind == "math":
        errors += [f"{where}: {e}" for e in validate_latex(el.get("latex") or "")]
    elif kind == "axes":
        for key in ("x_range", "y_range"):
            rng = data.get(key)
            if not (isinstance(rng, list) and len(rng) == 3 and all(isinstance(v, (int, float)) for v in rng)
                    and rng[0] < rng[1] and rng[2] > 0):
                errors.append(f"{where}: data.{key} deve ser [mín, máx, passo] com mín < máx e passo > 0.")
    elif kind == "function_graph":
        if not seen_axes:
            errors.append(f"{where}: precisa de um elemento 'axes' antes, no mesmo passo.")
        rng = data.get("x_range")
        if not (isinstance(rng, list) and len(rng) == 2 and rng[0] < rng[1]):
            errors.append(f"{where}: data.x_range deve ser [mín, máx].")
        else:
            try:
                sample_range(to_callable(el.get("content") or ""), float(rng[0]), float(rng[1]))
            except SafeMathError as exc:
                errors.append(f"{where}: expressão inválida: {exc}")
    elif kind == "point":
        if not _is_pair(el.get("coordinates")):
            errors.append(f"{where}: coordinates = [x, y] é obrigatório.")
    elif kind in ("line", "segment", "vector"):
        if not (_is_pair(data.get("start")) and _is_pair(data.get("end"))):
            errors.append(f"{where}: data.start e data.end ([x, y]) são obrigatórios.")
    elif kind == "circle":
        center = el.get("coordinates") or data.get("center")
        radius = data.get("radius")
        if not _is_pair(center) or not (isinstance(radius, (int, float)) and radius > 0):
            errors.append(f"{where}: centro ([x, y]) e data.radius > 0 são obrigatórios.")
    elif kind == "polygon":
        vertices = data.get("vertices")
        if not (isinstance(vertices, list) and len(vertices) >= 3 and all(_is_pair(v) for v in vertices)):
            errors.append(f"{where}: data.vertices precisa de ao menos 3 pontos [x, y].")
    elif kind == "brace":
        target = data.get("target_id")
        if target not in step_elements or target == eid:
            errors.append(f"{where}: data.target_id deve ser outro elemento do mesmo passo.")
    elif kind == "table":
        rows = data.get("rows")
        if not (isinstance(rows, list) and 1 <= len(rows) <= 8 and all(isinstance(r, list) and 1 <= len(r) <= 6 for r in rows)):
            errors.append(f"{where}: data.rows deve ter 1 a 8 linhas com 1 a 6 colunas.")
    elif kind == "diagram":
        template = data.get("template")
        if template not in TEMPLATES:
            errors.append(f"{where}: template desconhecido {template!r}; use um de {list(TEMPLATES)}.")
        else:
            errors += [f"{where}: {e}" for e in validate_visual(template, data.get("params"))]
    return errors


def check_spec(spec: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Devolve (erros, avisos) da especificação, depois da validação do schema."""
    errors = list(validate("animation-spec", spec))
    if errors:
        return errors, []
    warnings: list[str] = []

    steps = spec["steps"]
    if len(steps) > MAX_STEPS:
        errors.append(f"No máximo {MAX_STEPS} passos (há {len(steps)}).")

    all_ids: set[str] = set()
    for step in steps:
        sid = step["step_id"]
        elements = step["elements"]
        if len(elements) > MAX_ELEMENTS_PER_STEP:
            errors.append(f"Passo {sid}: no máximo {MAX_ELEMENTS_PER_STEP} elementos.")
        by_id: dict[str, dict[str, Any]] = {}
        for el in elements:
            if el["id"] in all_ids:
                errors.append(f"Passo {sid}: id de elemento repetido: {el['id']!r}.")
            all_ids.add(el["id"])
            by_id[el["id"]] = el

        seen_axes = False
        for el in elements:
            errors += [f"Passo {sid}: {e}" for e in _check_element(el, by_id, seen_axes)]
            if el["type"] == "axes":
                seen_axes = True

        targeted: set[str] = set()
        for index, action in enumerate(step["actions"], 1):
            name = action["action"]
            where = f"Passo {sid}, ação {index} ({name})"
            if name == "wait":
                waited = action.get("duration_seconds")
                if waited is None:
                    errors.append(f"{where}: duration_seconds é obrigatório.")
                elif not (0 <= waited <= 30):
                    errors.append(f"{where}: duration_seconds fora de 0..30.")
                continue
            ids = list(action.get("target_ids") or [])
            if name == "transform":
                src, dst = action.get("from_ids") or [], action.get("to_ids") or []
                if not src or not dst:
                    errors.append(f"{where}: from_ids e to_ids são obrigatórios.")
                ids = list(src) + list(dst)
            elif not ids:
                errors.append(f"{where}: target_ids vazio.")
            if name == "move_to" and not action.get("destination"):
                errors.append(f"{where}: destination é obrigatório.")
            allowed = ACTION_TARGET_TYPES.get(name)
            for target in ids:
                if target not in by_id:
                    errors.append(f"{where}: elemento {target!r} não existe neste passo.")
                    continue
                targeted.add(target)
                if allowed is not None and by_id[target]["type"] not in allowed:
                    errors.append(f"{where}: {name!r} não se aplica a elementos do tipo {by_id[target]['type']!r} ({target!r}).")
            duration = action.get("duration_seconds")
            if duration is not None and not (0 <= duration <= 30):
                errors.append(f"{where}: duration_seconds fora de 0..30.")
        for el in elements:
            if el["id"] not in targeted and el["type"] != "brace":
                warnings.append(f"Passo {sid}: elemento {el['id']!r} nunca é exibido (nenhuma ação o usa).")
    return errors, warnings


def validate_spec(spec: dict[str, Any]) -> list[str]:
    """Erros (lista vazia = válido). Os avisos ficam disponíveis em ``check_spec``."""
    return check_spec(spec)[0]


def load_spec(path: str | Path) -> dict[str, Any]:
    try:
        spec = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SpecError(f"Não consegui ler a especificação {path}: {exc}") from exc
    errors, _ = check_spec(spec)
    if errors:
        raise SpecError("Especificação inválida:\n- " + "\n- ".join(errors[:15]))
    return spec
