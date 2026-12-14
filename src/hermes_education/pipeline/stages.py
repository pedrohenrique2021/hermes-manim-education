"""Etapas que usam o LLM, sempre dentro de um laço **gerar → validar → corrigir**.

O padrão é o mesmo em todas as etapas (e é o coração de um agente embarcado simples):

1. o modelo responde (saída estruturada pelo schema, quando o servidor suporta);
2. o código extrai o JSON e valida (schema + regras semânticas);
3. se houver erros, eles voltam ao modelo como mensagem de correção;
4. depois de ``attempts`` tentativas sem sucesso, a etapa falha com os erros à vista.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import LLMError, SafeMathError, StageError
from ..llm.base import LLMClient
from ..question_understanding.core import AnalysisValidationError, extract_json_object
from ..safe_math import evaluate, to_latex
from ..schemas import derive_llm_schema, validate, validate_with
from . import prompts
from .verify import verify_solution
from .visual_hints import validate_visual

Validator = Callable[[dict[str, Any]], list[str]]


@dataclass
class Transcript:
    """Registro de tudo o que foi pedido ao modelo (vai para ``llm-transcript.jsonl``)."""

    entries: list[dict[str, Any]] = field(default_factory=list)

    def add(self, **kw: Any) -> None:
        self.entries.append(kw)


def run_json_stage(
    client: LLMClient,
    stage: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any],
    *,
    validators: list[Validator] | None = None,
    normalize: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    attempts: int = 3,
    transcript: Transcript | None = None,
    temperature: float = 0.0,
) -> dict[str, Any]:
    history = list(messages)
    last_errors: list[str] = []
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        try:
            raw = client.chat(history, schema=schema, temperature=temperature, stage=stage)
        except LLMError as exc:
            if transcript:
                transcript.add(stage=stage, attempt=attempt, error=str(exc))
            raise
        errors: list[str] = []
        artifact: dict[str, Any] | None = None
        try:
            artifact = extract_json_object(raw)
        except AnalysisValidationError as exc:
            errors = [str(exc)]
        if artifact is not None:
            if normalize:
                artifact = normalize(artifact)
            errors = validate_with(schema, artifact)
            if not errors:
                for validator in validators or []:
                    errors += validator(artifact)
        if transcript:
            transcript.add(stage=stage, attempt=attempt, seconds=round(time.monotonic() - started, 2),
                           response=raw, errors=errors)
        if not errors and artifact is not None:
            return artifact
        last_errors = errors
        history = history + [{"role": "assistant", "content": raw}, prompts.repair_message(errors)]
    raise StageError(stage, f"Sem resposta válida depois de {attempts} tentativas.", last_errors)


# ---------------------------------------------------------------------------
# Etapa 1: análise
# ---------------------------------------------------------------------------
def _norm_space(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def evidence_warnings(analysis: dict[str, Any], question: dict[str, Any]) -> list[str]:
    """Trechos de ``source_evidence`` que não aparecem no enunciado (aviso, não bloqueia)."""
    haystack = _norm_space(question["statement"] + " " + " ".join(c["text"] for c in question["choices"]))
    out = []
    for item in analysis["given_data"]:
        evidence = _norm_space(item["source_evidence"])
        if evidence and evidence not in haystack:
            out.append(f"Evidência não encontrada literalmente no enunciado: {item['source_evidence']!r}")
    return out


def analyze(client: LLMClient, question: dict[str, Any], *, attempts: int = 3,
            transcript: Transcript | None = None) -> tuple[dict[str, Any], list[str]]:
    schema = derive_llm_schema("question-analysis", prompts.ANALYSIS_CODE_FIELDS)
    llm_part = run_json_stage(
        client, "analysis", prompts.analysis_messages(question), schema,
        attempts=attempts, transcript=transcript,
    )
    analysis = {
        "schema_version": "1.1",
        "question_id": question["question_id"],
        "source": question["source"],
        "statement": question["statement"],
        "choices": question["choices"],
        "official_answer": question["official_answer"],
        **llm_part,
    }
    if question["subject_hint"]:
        analysis["subject"] = question["subject_hint"]
    errors = validate("question-analysis", analysis)
    if errors:
        raise StageError("analysis", "A análise montada é inválida.", errors)
    return analysis, evidence_warnings(analysis, question)


# ---------------------------------------------------------------------------
# Etapa 2: resolução
# ---------------------------------------------------------------------------
def _shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def normalize_draft(draft: dict[str, Any]) -> dict[str, Any]:
    """Consertos mecânicos que não valem uma nova chamada ao modelo (ids, ordem, tamanhos)."""
    draft = dict(draft)
    steps = sorted((s for s in draft.get("steps", []) if isinstance(s, dict)), key=lambda s: s.get("order", 0) if isinstance(s.get("order"), int) else 0)
    key_points = [k for k in draft.get("key_points", []) if isinstance(k, dict)]
    remap = {}
    for i, kp in enumerate(key_points, 1):
        remap[kp.get("id")] = f"K{i}"
        kp["id"] = f"K{i}"
    for i, step in enumerate(steps, 1):
        step["step_id"], step["order"] = f"S{i}", i
        step["goal"] = _shorten(str(step.get("goal", "")), 90)
        step["reasoning"] = _shorten(str(step.get("reasoning", "")), 220)
        step["key_point_ids"] = [remap[k] for k in step.get("key_point_ids", []) if k in remap]
        step.setdefault("units", [])
        for field_name in ("expression_before", "expression_after"):
            value = step.get(field_name)
            if isinstance(value, str) and not value.strip():
                step[field_name] = None
        if step.get("visual") is not None and isinstance(step["visual"], dict):
            step["visual"].setdefault("params", {})
    draft["steps"], draft["key_points"] = steps, key_points
    answer = draft.get("computed_answer")
    if isinstance(answer, dict):
        if isinstance(answer.get("choice"), str):
            answer["choice"] = answer["choice"].strip().strip(").").upper() or None
        if isinstance(answer.get("value"), (int, float)):
            answer["value"] = str(answer["value"])
    error = draft.get("common_error")
    if isinstance(error, dict) and isinstance(error.get("description"), str):
        error["description"] = _shorten(error["description"], 220)
        if isinstance(error.get("wrong_choice"), str):
            error["wrong_choice"] = error["wrong_choice"].strip().strip(").").upper() or None
    return draft


def solution_validator(question: dict[str, Any]) -> Validator:
    labels = {c["label"] for c in question["choices"]}

    def check(draft: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        for step in draft["steps"]:
            for field_name in ("expression_before", "expression_after"):
                value = step.get(field_name)
                if value:
                    try:
                        to_latex(value)
                    except SafeMathError as exc:
                        errors.append(
                            f"Passo {step['step_id']}: {field_name} inválida ({exc}). Escreva só a expressão em sintaxe "
                            "Python (**, *, /) ou use null se o passo não tem conta."
                        )
            if step.get("visual"):
                errors += [f"Passo {step['step_id']}: {e}" for e in validate_visual(step["visual"]["kind"], step["visual"].get("params"))]
        try:
            evaluate(draft["check_expression"])
        except SafeMathError as exc:
            errors.append(f"check_expression inválida ({exc}).")
        choice = draft["computed_answer"].get("choice")
        if labels and not choice:
            errors.append("Informe computed_answer.choice (a letra da alternativa que corresponde ao seu resultado).")
        if choice and labels and choice not in labels:
            errors.append(f"computed_answer.choice={choice!r} não é uma alternativa válida ({sorted(labels)}).")
        return errors

    return check


FEEDBACK_HIDDEN = ("Gabarito oficial",)


def _critic_feedback(plan: dict[str, Any]) -> list[str]:
    """Mensagens do verificador que podem voltar ao modelo (sem revelar o gabarito)."""
    out = []
    for line in plan["verification"]["details"]:
        if any(line.startswith(h) for h in FEEDBACK_HIDDEN):
            continue
        if line.startswith("check_expression =") or line.startswith("A conta coincide") or line.startswith("Sem gabarito"):
            continue
        out.append(line)
    if plan["answer_match"] is False:
        out.append("A resposta não coincide com o gabarito oficial (que não será revelado). Revise o raciocínio e a conta.")
    return out


def solve(client: LLMClient, question: dict[str, Any], analysis: dict[str, Any], *, attempts: int = 3,
          transcript: Transcript | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve e verifica. Devolve (SolutionPlan, info) onde info conta as rodadas do crítico."""
    schema = derive_llm_schema("solution-draft", prompts.SOLUTION_CODE_FIELDS)
    messages = prompts.solution_messages(question, analysis)
    info = {"critic_rounds": 0, "retried_after_official_mismatch": False}
    plan: dict[str, Any] | None = None
    for round_number in range(1, attempts + 1):
        llm_part = run_json_stage(
            client, "solution", messages, schema, validators=[solution_validator(question)],
            normalize=normalize_draft, attempts=attempts, transcript=transcript,
        )
        draft = {"schema_version": "1.1", "question_id": question["question_id"], **llm_part}
        plan = verify_solution(draft, question)
        if plan["status"] in ("verified", "consistent"):
            return plan, info
        feedback = _critic_feedback(plan)
        if round_number == attempts or not feedback:
            break
        info["critic_rounds"] += 1
        if plan["answer_match"] is False:
            info["retried_after_official_mismatch"] = True
        messages = messages + [
            {"role": "assistant", "content": json.dumps(llm_part, ensure_ascii=False)},
            prompts.repair_message(feedback),
        ]
    assert plan is not None
    return plan, info
