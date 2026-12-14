"""Compositor: transforma análise + solução verificada em um ``AnimationSpec``.

Decisão de projeto: o modelo **não** escreve a especificação da animação. Ele só
raciocina (análise e solução); o código decide a coreografia. Isso elimina uma classe
inteira de erros (ids, coordenadas, ações inventadas) e deixa o vídeo previsível.
"""

from __future__ import annotations

import re
import textwrap
from typing import Any

from ..errors import SafeMathError, SpecError
from ..safe_math import fmt_number, split_relation, to_latex, validate_latex, with_unit
from ..schemas import validate
from .visual_hints import compose_visual

WRAP = 62


def _wrap(text: str, width: int = WRAP) -> str:
    return "\n".join(textwrap.wrap(" ".join(text.split()), width=width)) or text


def _element(id_: str, type_: str, *, content: str | None = None, latex: str | None = None,
             role: str = "neutral", data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": id_, "type": type_, "content": content, "latex": latex, "label": None,
            "coordinates": None, "data": data, "role": role}


def _action(action: str, targets: list[str], duration: float | None = None, explanation: str | None = None,
            **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"action": action, "target_ids": targets, "duration_seconds": duration, "explanation": explanation}
    out.update(extra)
    return out


def _math_or_text(id_: str, expression: str, role: str) -> dict[str, Any]:
    """Elemento ``math`` (LaTeX gerado do SymPy) ou, se não der, ``text`` com a expressão crua."""
    try:
        latex = to_latex(expression)
        if not validate_latex(latex):
            return _element(id_, "math", latex=latex, role=role)
    except SafeMathError:
        pass
    return _element(id_, "text", content=_wrap(expression), role=role)


def _equality_or_after(id_: str, before: str, after: str) -> dict[str, Any]:
    """Resultado do passo: a conta completa ``antes = depois`` (quando nenhum dos lados já é equação)."""
    try:
        if split_relation(before) is None and split_relation(after) is None:
            latex = f"{to_latex(before)} = {to_latex(after)}"
            if not validate_latex(latex):
                return _element(id_, "math", latex=latex, role="change")
    except SafeMathError:
        pass
    return _math_or_text(id_, after, "change")


def summarize_statement(statement: str, limit: int = 260) -> str:
    text = " ".join(statement.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    sentence_end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    if sentence_end > limit * 0.5:
        return cut[: sentence_end + 1]
    return cut.rsplit(" ", 1)[0] + "…"


def _format_value(item: dict[str, Any]) -> str:
    value = item["value"]
    text = value if isinstance(value, str) else fmt_number(float(value))
    return f"{item['name']}: {with_unit(text, item.get('unit') if not isinstance(value, str) else None)}"


def _intro_step(analysis: dict[str, Any]) -> dict[str, Any]:
    elements: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    for i, item in enumerate(analysis["given_data"][:4]):
        el = _element(f"a0-dado{i}", "text", content=_wrap(_format_value(item)), role="given")
        elements.append(el)
        actions.append(_action("write", [el["id"]], 1.0, "Dados do enunciado (em azul)." if i == 0 else None))
    ask = _element("a0-pergunta", "text", content=_wrap("Pergunta: " + analysis["objective"]), role="neutral")
    elements.append(ask)
    actions.append(_action("write", [ask["id"]], 1.2, "O que a questão pede."))
    return {"step_id": "A0", "title": "O que a questão dá e pede", "key_point_ids": [], "solution_step_ids": [],
            "elements": elements, "actions": actions, "wait_seconds": 1.5}


def _solution_step(index: int, step: dict[str, Any]) -> dict[str, Any]:
    pre = f"a{index}"
    elements: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []

    law = step.get("formula_or_law")
    if law:
        el = _element(f"{pre}-lei", "text", content=_wrap("Usando: " + law), role="neutral")
        elements.append(el)
        actions.append(_action("write", [el["id"]], 1.2))

    before, after = step.get("expression_before"), step.get("expression_after")
    if before and after:
        b = _math_or_text(f"{pre}-antes", before, "given")
        a = _equality_or_after(f"{pre}-depois", before, after)
        elements += [b, a]
        actions.append(_action("write", [b["id"]], 1.2))
        actions.append(_action("transform", [], 1.6, None, from_ids=[b["id"]], to_ids=[a["id"]]))
    elif before or after:
        el = _math_or_text(f"{pre}-expr", after or before, "change" if after else "given")
        elements.append(el)
        actions.append(_action("write", [el["id"]], 1.4))

    subst = step.get("substitution")
    if subst:
        el = _element(f"{pre}-subst", "text", content=_wrap("Substituindo: " + subst), role="neutral")
        elements.append(el)
        actions.append(_action("write", [el["id"]], 1.0))

    result = step.get("result")
    if result and result != after:
        el = _element(f"{pre}-resultado", "text", content=_wrap(result), role="change")
        elements.append(el)
        actions.append(_action("write", [el["id"]], 1.0))

    if step.get("visual"):
        v_elements, v_actions = compose_visual(step["visual"]["kind"], step["visual"].get("params"), f"{pre}-v")
        elements += v_elements
        actions += v_actions

    if not actions:  # passo só com raciocínio: mostra o texto na tela
        el = _element(f"{pre}-razao", "text", content=_wrap(step["reasoning"]), role="neutral")
        elements.append(el)
        actions.append(_action("write", [el["id"]], 1.6))
    else:  # a legenda (o "porquê") aparece uma única vez, na primeira ação
        actions[0]["explanation"] = step["reasoning"]

    return {"step_id": f"A{index}", "title": step["goal"], "key_point_ids": list(step.get("key_point_ids", [])),
            "solution_step_ids": [step["step_id"]], "elements": elements, "actions": actions, "wait_seconds": 1.5}


def _answer_step(index: int, plan: dict[str, Any], choices: list[dict[str, str]]) -> dict[str, Any]:
    answer = plan["computed_answer"]
    value = re.sub(r"^-(?=\d)", "−", str(answer["value"]))
    elements = [_element(f"a{index}-resposta", "text", content=f"Resposta: {with_unit(value, answer.get('unit'))}", role="answer")]
    actions = [_action("write", [f"a{index}-resposta"], 1.5, "Resultado final.")]
    if answer.get("choice"):
        letter = answer["choice"]
        text = next((c["text"] for c in choices if c["label"] == letter), "")
        elements.append(_element(f"a{index}-alt", "text", content=_wrap(f"Alternativa {letter}" + (f": {text}" if text else "")),
                                 role="answer"))
        actions.append(_action("write", [f"a{index}-alt"], 1.0, None))
    note = {
        "verified": "Conferido com o gabarito oficial.",
        "consistent": "Sem gabarito oficial: conta conferida internamente, resposta não confirmada.",
    }.get(plan["status"], "Atenção: resposta NÃO verificada. Revise antes de usar.")
    elements.append(_element(f"a{index}-nota", "text", content=_wrap(note), role="neutral"))
    actions.append(_action("fade_in", [f"a{index}-nota"], 0.8, None))
    return {"step_id": f"A{index}", "title": "Resposta", "key_point_ids": [], "solution_step_ids": [],
            "elements": elements, "actions": actions, "wait_seconds": 2.0}


def _error_step(index: int, error: dict[str, Any]) -> dict[str, Any]:
    text = "Erro comum: " + error["description"]
    if error.get("wrong_choice"):
        text += f" (leva à alternativa {error['wrong_choice']})"
    el = _element(f"a{index}-erro", "text", content=_wrap(text), role="common_error")
    return {"step_id": f"A{index}", "title": "Cuidado com o erro comum", "key_point_ids": [], "solution_step_ids": [],
            "elements": [el], "actions": [_action("write", [el["id"]], 1.6, "Um engano frequente nesta questão.")],
            "wait_seconds": 1.5}


def compose_animation_spec(question: dict[str, Any], analysis: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    steps = [_intro_step(analysis)]
    for i, step in enumerate(plan["steps"], 1):
        steps.append(_solution_step(i, step))
    steps.append(_answer_step(len(steps), plan, question["choices"]))
    if plan.get("common_error"):
        steps.append(_error_step(len(steps), plan["common_error"]))

    full_text = question["statement"]
    if question["choices"]:
        full_text += "\n" + "\n".join(f"{c['label']}) {c['text']}" for c in question["choices"])
    spec = {
        "schema_version": "1.1",
        "question_id": question["question_id"],
        "scene": {"id": re.sub(r"[^a-z0-9-]", "-", question["question_id"]), "aspect_ratio": "16:9", "background": None},
        "style": "mixed",
        "audio": False,
        "persistent_context": {"text": full_text, "summary": summarize_statement(question["statement"]), "visible": True},
        "steps": steps,
    }
    errors = validate("animation-spec", spec)
    if errors:
        raise SpecError("A especificação composta é inválida: " + "; ".join(errors[:5]))
    return spec
