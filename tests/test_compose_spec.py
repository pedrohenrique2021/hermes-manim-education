"""Composição determinística da AnimationSpec e validação semântica."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from conftest import demo_files
from hermes_education.intake import normalize_question
from hermes_education.pipeline.compose import compose_animation_spec
from hermes_education.pipeline.verify import verify_solution
from hermes_education.renderer.spec import check_spec, load_spec, validate_spec
from hermes_education.errors import SpecError

ROOT = Path(__file__).resolve().parents[1]


def _spec(name: str):
    q, ana, sol = demo_files(name)
    question = normalize_question(q["statement"], question_id=q["question_id"], subject=q["subject"],
                                  official_answer=q["official_answer"])
    analysis = {"schema_version": "1.1", "question_id": question["question_id"], "statement": question["statement"],
                "choices": question["choices"], "official_answer": question["official_answer"],
                "source": question["source"], **ana}
    plan = verify_solution({"schema_version": "1.1", "question_id": question["question_id"], **sol}, question)
    return compose_animation_spec(question, analysis, plan)


@pytest.mark.parametrize("name", ["area-hectare", "funcao-minimo", "mruv-distancia", "plano-inclinado",
                                  "porcentagem-desconto"])
def test_composed_spec_is_valid_and_deterministic(name):
    spec = _spec(name)
    errors, _warnings = check_spec(spec)
    assert errors == []
    assert spec == _spec(name)                      # mesma entrada → mesmo vídeo
    assert 3 <= len(spec["steps"]) <= 12
    assert any(el.get("role") == "answer" for st in spec["steps"] for el in st["elements"])


def test_spec_keeps_the_answer_visible_and_the_common_error_marked():
    spec = _spec("funcao-minimo")
    roles = {el.get("role") for st in spec["steps"] for el in st["elements"]}
    assert {"answer", "common_error"} <= roles


def test_examples_in_repo_are_valid():
    for name in ("quadratic-function.animation-spec.example.json", "full-features.animation-spec.json"):
        errors, _ = check_spec(json.loads((ROOT / "examples" / name).read_text(encoding="utf-8")))
        assert errors == [], name


def _mutate(spec, fn):
    bad = copy.deepcopy(spec)
    fn(bad)
    return validate_spec(bad)


def test_action_on_unknown_element_is_rejected():
    spec = _spec("funcao-minimo")
    errors = _mutate(spec, lambda s: s["steps"][0]["actions"].append({"action": "fade_in", "target_ids": ["nao-existe"]}))
    assert any("não existe" in e for e in errors)


def test_duplicate_element_ids_are_rejected():
    spec = _spec("funcao-minimo")

    def dup(s):
        s["steps"][1]["elements"].append(copy.deepcopy(s["steps"][0]["elements"][0]))

    assert any("repetido" in e for e in _mutate(spec, dup))


def test_unknown_action_and_element_type_fail_schema():
    spec = _spec("funcao-minimo")
    assert _mutate(spec, lambda s: s["steps"][0]["actions"].append({"action": "explodir", "target_ids": ["x"]}))
    assert _mutate(spec, lambda s: s["steps"][0]["elements"][0].update(type="script"))


def test_wait_requires_duration_and_transform_requires_ids():
    spec = _spec("funcao-minimo")
    assert any("duration_seconds" in e for e in _mutate(spec, lambda s: s["steps"][0]["actions"].append({"action": "wait", "target_ids": []})))
    assert any("fora de 0..30" in e for e in _mutate(
        spec, lambda s: s["steps"][0]["actions"].append({"action": "wait", "target_ids": [], "duration_seconds": 99})))
    assert any("from_ids" in e for e in _mutate(
        spec, lambda s: s["steps"][0]["actions"].append({"action": "transform", "target_ids": []})))


def test_load_spec_errors(tmp_path):
    with pytest.raises(SpecError):
        load_spec(tmp_path / "nao-existe.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(SpecError):
        load_spec(bad)
