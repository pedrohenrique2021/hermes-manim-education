"""Verificador determinístico: a resposta do modelo só vale se a conta confirmar."""

from __future__ import annotations

import copy

import pytest

from conftest import demo_files
from hermes_education.intake import normalize_question
from hermes_education.pipeline.verify import verify_solution
from hermes_education.schemas import validate


def _setup(name: str, official: str | None = "keep"):
    q, _ana, sol = demo_files(name)
    ans = q["official_answer"] if official == "keep" else official
    question = normalize_question(q["statement"], question_id=q["question_id"], subject=q["subject"], official_answer=ans)
    draft = {"schema_version": "1.1", "question_id": question["question_id"], **sol}
    return question, draft


def test_every_demo_is_verified_against_official_answer(demo_names):
    for name in demo_names:
        question, draft = _setup(name)
        plan = verify_solution(draft, question)
        assert plan["status"] == "verified", (name, plan["verification"])
        assert plan["answer_match"] is True
        assert plan["matched_choice"] == question["official_answer"]
        assert validate("solution-plan", plan) == []


def test_without_official_answer_is_only_consistent():
    question, draft = _setup("funcao-minimo", official=None)
    plan = verify_solution(draft, question)
    assert plan["status"] == "consistent"
    assert plan["answer_match"] is None


def test_wrong_official_answer_is_not_verified():
    question, draft = _setup("funcao-minimo", official="B")
    plan = verify_solution(draft, question)
    assert plan["status"] != "verified"
    assert plan["answer_match"] is False


def test_declared_value_that_disagrees_with_calculation_fails():
    question, draft = _setup("funcao-minimo")
    draft["computed_answer"]["value"] = "7"
    plan = verify_solution(draft, question)
    assert plan["status"] == "failed"


def test_wrong_calculation_does_not_match_any_choice():
    question, draft = _setup("funcao-minimo")
    draft["check_expression"] = "3**2-6*3+10"       # 1 → alternativa C, não a declarada (A)
    draft["computed_answer"]["value"] = "1"
    plan = verify_solution(draft, question)
    assert plan["status"] != "verified"


def test_invalid_check_expression_needs_review():
    question, draft = _setup("funcao-minimo")
    draft["check_expression"] = "__import__('os').system('echo hacked')"
    plan = verify_solution(draft, question)
    assert plan["status"] == "needs_review"
    assert any("check_expression" in d for d in plan["verification"]["details"])


@pytest.mark.parametrize("name", ["area-hectare", "mruv-distancia", "plano-inclinado", "porcentagem-desconto"])
def test_input_is_not_mutated(name):
    question, draft = _setup(name)
    before = copy.deepcopy(draft)
    verify_solution(draft, question)
    assert draft == before
