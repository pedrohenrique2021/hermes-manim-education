"""Etapas com LLM: laço gerar → validar → corrigir, usando o servidor HTTP falso (sem modelo real)."""

from __future__ import annotations

import json

import pytest

from conftest import demo_files, replay_texts
from hermes_education.errors import LLMError, StageError
from hermes_education.intake import normalize_question
from hermes_education.llm.ollama import OllamaClient
from hermes_education.pipeline import prompts
from hermes_education.pipeline.stages import Transcript, analyze, run_json_stage, solve
from hermes_education.schemas import derive_llm_schema


def _question(name: str):
    q, _a, _s = demo_files(name)
    return normalize_question(q["statement"], question_id=q["question_id"], subject=q["subject"],
                              official_answer=q["official_answer"])


def test_first_answer_valid_needs_one_call(fake_llm):
    ana, _ = replay_texts("funcao-minimo")
    fake_llm.queue(ana)
    client = OllamaClient("fake", fake_llm.url)
    transcript = Transcript()
    analysis, warnings = analyze(client, _question("funcao-minimo"), transcript=transcript)
    assert analysis["status"] == "ready_for_solution" and len(fake_llm.chat_payloads()) == 1
    assert transcript.entries[0]["errors"] == []


def test_invalid_json_is_repaired_with_error_feedback(fake_llm):
    ana, _ = replay_texts("funcao-minimo")
    fake_llm.queue("isto não é JSON", ana)
    client = OllamaClient("fake", fake_llm.url)
    analysis, _ = analyze(client, _question("funcao-minimo"))
    payloads = fake_llm.chat_payloads()
    assert len(payloads) == 2
    # a 2ª chamada carrega a resposta ruim + a mensagem de correção
    assert payloads[1]["messages"][-2] == {"role": "assistant", "content": "isto não é JSON"}
    assert payloads[1]["messages"][-1]["role"] == "user"
    assert analysis["question_id"] == "demo-funcao-minimo"


def test_gives_up_after_n_attempts_with_errors_attached(fake_llm):
    fake_llm.queue("nada", "ainda nada", "nem aqui")
    client = OllamaClient("fake", fake_llm.url)
    with pytest.raises(StageError) as info:
        analyze(client, _question("funcao-minimo"), attempts=3)
    assert info.value.stage == "analysis" and info.value.errors
    assert len(fake_llm.chat_payloads()) == 3


def test_server_error_is_llm_error(fake_llm):
    fake_llm.queue((500, "boom"))
    client = OllamaClient("fake", fake_llm.url)
    with pytest.raises(LLMError):
        analyze(client, _question("funcao-minimo"))


def test_schema_is_sent_as_structured_output(fake_llm):
    ana, _ = replay_texts("funcao-minimo")
    fake_llm.queue(ana)
    analyze(OllamaClient("fake", fake_llm.url), _question("funcao-minimo"))
    payload = fake_llm.chat_payloads()[0]
    assert isinstance(payload["format"], dict) and payload["think"] is False
    assert payload["options"]["num_ctx"] >= 8192
    # campos preenchidos pelo código não são pedidos ao modelo
    for code_field in prompts.ANALYSIS_CODE_FIELDS:
        assert code_field not in payload["format"]["properties"]


def test_solution_verified_on_first_try(fake_llm):
    ana, sol = replay_texts("mruv-distancia")
    fake_llm.queue(sol)
    q = _question("mruv-distancia")
    plan, info = solve(OllamaClient("fake", fake_llm.url), q, json.loads(ana) | {"question_id": q["question_id"]})
    assert plan["status"] == "verified" and info["critic_rounds"] == 0


def test_wrong_answer_triggers_critic_round_then_recovers(fake_llm):
    _ana, sol = replay_texts("funcao-minimo")
    bad = json.loads(sol)
    bad["check_expression"] = "3**2-6*3+10"
    bad["computed_answer"] = {"value": "1", "choice": "C", "unit": None}
    fake_llm.queue(json.dumps(bad), sol)
    q = _question("funcao-minimo")
    ana = json.loads(replay_texts("funcao-minimo")[0]) | {"question_id": q["question_id"]}
    plan, info = solve(OllamaClient("fake", fake_llm.url), q, ana)
    assert plan["status"] == "verified"
    assert info["critic_rounds"] == 1 and info["retried_after_official_mismatch"] is True
    # o gabarito oficial nunca é revelado ao modelo
    assert all("Gabarito" not in m["content"] or "não será revelado" in m["content"]
               for p in fake_llm.chat_payloads() for m in p["messages"][-1:])


def test_run_json_stage_uses_custom_validators():
    class Stub:
        name, model = "stub", "stub"
        calls = 0

        def chat(self, messages, **kw):
            Stub.calls += 1
            return json.dumps({"x": Stub.calls})

        def health(self):
            return {}

    schema = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}
    out = run_json_stage(Stub(), "t", [{"role": "user", "content": "oi"}], schema,
                         validators=[lambda a: [] if a["x"] >= 2 else ["x precisa ser >= 2"]])
    assert out == {"x": 2} and Stub.calls == 2


def test_derive_llm_schema_removes_code_fields():
    schema = derive_llm_schema("question-analysis", prompts.ANALYSIS_CODE_FIELDS)
    assert "statement" not in schema["properties"] and "required" in schema
    assert "statement" not in schema["required"]
