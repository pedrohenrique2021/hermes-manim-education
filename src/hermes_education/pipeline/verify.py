"""Verificação determinística da solução (nenhuma chamada a LLM).

O modelo escreve ``check_expression``; **o código** a calcula e compara com as
alternativas, com a resposta que o modelo declarou e com o gabarito oficial.

Honestidade sobre o que isto garante:

* ``verified``   — a conta bate com o gabarito oficial informado pelo usuário;
* ``consistent`` — a conta bate com uma única alternativa e com o que o modelo
  declarou, mas **não há gabarito** para confirmar (consistência interna);
* ``needs_review`` / ``failed`` — algo não fechou; o pipeline para por padrão.
"""

from __future__ import annotations

import copy
from typing import Any

import sympy

from ..errors import SafeMathError, StageError
from ..safe_math import choice_values, evaluate, to_float, values_match
from ..schemas import validate

_SAMPLE_POINTS = (2, 3, 5, 7, -4)
METHOD = "safe_eval(check_expression) vs alternativas, resposta declarada e gabarito oficial"


def _steps_equivalent(before: str, after: str) -> tuple[bool | None, str]:
    """True/False se as duas expressões são equivalentes; None se não deu para checar."""
    try:
        a, b = evaluate(before), evaluate(after)
    except SafeMathError as exc:
        return None, f"não verificado ({exc})"
    if isinstance(a, tuple) or isinstance(b, tuple):
        return None, "não verificado (tupla)"
    symbols = sorted(a.free_symbols | b.free_symbols, key=str)
    try:
        if not symbols:
            return bool(sympy.simplify(a - b) == 0), "numérica"
        for i in range(len(_SAMPLE_POINTS)):
            subs = {s: _SAMPLE_POINTS[(i + j) % len(_SAMPLE_POINTS)] + sympy.Rational(1, 3 + j) for j, s in enumerate(symbols)}
            va, vb = a.subs(subs), b.subs(subs)
            if not (va.is_number and vb.is_number) or va.has(sympy.zoo, sympy.nan) or vb.has(sympy.zoo, sympy.nan):
                continue
            if abs(to_float(va) - to_float(vb)) > 1e-9 * max(1.0, abs(to_float(va))):
                return False, f"diferem em {subs}"
        return True, "simbólica (amostras)"
    except (TypeError, ValueError, ZeroDivisionError):
        return None, "não verificado (erro numérico)"


def _find_matching_choices(value: Any, choices: list[dict[str, str]]) -> list[str]:
    matches = []
    for choice in choices:
        if values_match(value, choice_values(choice["text"])):
            matches.append(choice["label"])
    return matches


def verify_solution(draft: dict[str, Any], question: dict[str, Any]) -> dict[str, Any]:
    """Transforma um ``SolutionDraft`` em ``SolutionPlan`` verificado."""
    plan = copy.deepcopy(draft)
    details: list[str] = []
    failed = False
    needs_review = False

    choices = question.get("choices") or []
    official = question.get("official_answer")
    declared_choice = (draft["computed_answer"].get("choice") or "").strip().upper() or None
    matched_choice: str | None = None
    answer_match: bool | None = None

    value: Any = None
    try:
        value = evaluate(draft["check_expression"])
    except SafeMathError as exc:
        needs_review = True
        details.append(f"check_expression inválida: {exc}")

    if value is not None and isinstance(value, tuple):
        needs_review = True
        details.append("A resposta tem vários valores; a conferência automática só cobre um valor numérico/simbólico.")
        value = None

    if value is not None:
        details.append(f"check_expression = {value} (≈ {to_float(value):.6g})" if value.is_number else f"check_expression = {value}")

        # 1) valor escrito pelo modelo em computed_answer.value
        declared = choice_values(draft["computed_answer"]["value"])
        if declared and not values_match(value, declared):
            failed = True
            details.append(f"O valor declarado ({draft['computed_answer']['value']!r}) não confere com a conta.")

        # 2) alternativas
        if choices:
            matches = _find_matching_choices(value, choices)
            if len(matches) == 1:
                matched_choice = matches[0]
                details.append(f"A conta coincide com a alternativa {matched_choice}.")
            elif not matches:
                needs_review = True
                details.append("Nenhuma alternativa coincide com a conta.")
            else:
                needs_review = True
                details.append(f"Mais de uma alternativa coincide com a conta: {', '.join(matches)}.")
            if matched_choice and declared_choice and declared_choice != matched_choice:
                failed = True
                details.append(f"O modelo declarou a alternativa {declared_choice}, mas a conta aponta {matched_choice}.")
            if matched_choice and not declared_choice:
                details.append("O modelo não declarou a alternativa; usei a que a conta indica.")

        # 3) gabarito oficial
        if official:
            if choices and official in {c["label"] for c in choices}:
                if matched_choice is not None:
                    answer_match = matched_choice == official
                    details.append(
                        f"Gabarito oficial {official}: " + ("confere." if answer_match else f"DIVERGE (a conta aponta {matched_choice}).")
                    )
                    failed = failed or not answer_match
            else:
                answer_match = values_match(value, choice_values(official))
                details.append(f"Gabarito oficial {official!r}: " + ("confere." if answer_match else "DIVERGE."))
                failed = failed or not answer_match
        else:
            details.append("Sem gabarito oficial: a verificação é só de consistência interna.")

    # 4) equivalência passo a passo
    step_issues = 0
    for step in plan["steps"]:
        before, after = step.get("expression_before"), step.get("expression_after")
        if before and after and "=" not in before and "=" not in after and "<" not in before + after and ">" not in before + after:
            ok, how = _steps_equivalent(before, after)
            if ok is False:
                step_issues += 1
                details.append(f"Passo {step['step_id']}: '{before}' e '{after}' não são equivalentes ({how}).")
            elif ok is None:
                details.append(f"Passo {step['step_id']}: {how}.")
    if step_issues:
        needs_review = True

    # decisão
    if failed:
        status, v_status = "failed", "failed"
    elif needs_review or value is None:
        status, v_status = "needs_review", "needs_human_review"
    elif official and answer_match:
        status, v_status = "verified", "passed"
    elif official and answer_match is None:
        status, v_status = "needs_review", "needs_human_review"
    elif choices and matched_choice is None:
        status, v_status = "needs_review", "needs_human_review"
    else:
        status, v_status = "consistent", "passed"

    if choices and matched_choice is not None and not plan["computed_answer"].get("choice"):
        plan["computed_answer"]["choice"] = matched_choice
    plan["official_answer"] = official
    plan["answer_match"] = answer_match
    plan["matched_choice"] = matched_choice
    plan["verification"] = {"method": METHOD, "status": v_status, "details": details}
    plan["status"] = status

    errors = validate("solution-plan", plan)
    if errors:
        raise StageError("verify", "Bug interno: o SolutionPlan gerado é inválido.", errors)
    return plan
