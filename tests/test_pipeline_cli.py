"""Pipeline completo e CLI, com um servidor de LLM falso (sem renderizar, para ser rápido)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import demo_files, replay_texts
from hermes_education import cli
from hermes_education.errors import LLMError, StageError
from hermes_education.llm.ollama import OllamaClient
from hermes_education.llm.replay import ReplayClient
from hermes_education.pipeline.runner import PipelineOptions, run_pipeline

DEMO = "funcao-minimo"


def _opts(tmp_path: Path, **kw):
    return PipelineOptions(out_dir=tmp_path, render=False, **kw)


def _statement() -> str:
    return demo_files(DEMO)[0]["statement"]


def test_pipeline_completes_and_writes_artifacts(tmp_path, fake_llm):
    ana, sol = replay_texts(DEMO)
    fake_llm.queue(ana, sol)
    result = run_pipeline(_statement(), OllamaClient("fake", fake_llm.url), _opts(tmp_path),
                          question_id="q1", subject="matematica", official_answer="A")
    assert result.status == "completed" and result.plan["status"] == "verified"
    names = {p.name for p in result.out_dir.iterdir()}
    assert {"question.json", "analysis.json", "solution-plan.json", "animation-spec.json",
            "llm-transcript.jsonl", "manifest.json"} <= names
    manifest = json.loads((result.out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed" and manifest["provider"] == "ollama"


def test_wrong_official_answer_blocks_without_video(tmp_path):
    client = ReplayClient.from_dir(Path(__import__("hermes_education.demo", fromlist=["x"]).DEMO_DIR) / DEMO)
    result = run_pipeline(_statement(), client, _opts(tmp_path, attempts=2), question_id="q2",
                          subject="matematica", official_answer="B")
    assert result.status == "blocked" and "não verificada" in result.reason.lower()
    assert not (result.out_dir / "animation-spec.json").exists()


def test_allow_unverified_still_composes(tmp_path):
    from hermes_education.demo import DEMO_DIR
    result = run_pipeline(_statement(), ReplayClient.from_dir(DEMO_DIR / DEMO),
                          _opts(tmp_path, attempts=2, allow_unverified=True),
                          question_id="q3", official_answer="B")
    assert result.status == "completed" and result.plan["status"] != "verified"
    assert (result.out_dir / "animation-spec.json").exists()


def test_model_that_never_returns_json_fails_with_stage_error(tmp_path, fake_llm):
    fake_llm.queue("bla", "bla", "bla")
    with pytest.raises(StageError):
        run_pipeline(_statement(), OllamaClient("fake", fake_llm.url), _opts(tmp_path), question_id="q4")
    manifest = json.loads((tmp_path / "q4" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed" and manifest["error"]["type"] == "StageError"


def test_llm_down_is_llm_error(tmp_path):
    with pytest.raises(LLMError):
        run_pipeline(_statement(), OllamaClient("m", "http://127.0.0.1:9", timeout=2), _opts(tmp_path), question_id="q5")


# --------------------------------------------------------------------------- CLI
def run_cli(capsys, *argv: str):
    code = cli.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_list_demos_and_version(capsys):
    code, out, _ = run_cli(capsys, "list-demos")
    assert code == 0 and DEMO in out
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0


def test_cli_validate_ok_and_invalid(capsys, tmp_path):
    root = Path(__file__).resolve().parents[1]
    code, _, _ = run_cli(capsys, "validate", "spec", str(root / "examples" / "full-features.animation-spec.json"))
    assert code == 0
    bad = tmp_path / "x.json"
    bad.write_text("{}", encoding="utf-8")
    code, _, _ = run_cli(capsys, "validate", "spec", str(bad))
    assert code == 2


def test_cli_solve_json_with_replay_provider(capsys, tmp_path):
    from hermes_education.demo import DEMO_DIR
    code, out, _ = run_cli(capsys, "solve", _statement(), "--provider", "replay", "--replay-dir",
                           str(DEMO_DIR / DEMO), "--answer", "A", "--id", "cli1", "--no-render", "--json",
                           "--quiet", "--out", str(tmp_path))
    data = json.loads(out)
    assert code == 0 and data["status"] == "completed" and data["verification"] == "verified"
    assert data["answer"]["choice"] == "A" and data["video"] is None


def test_cli_solve_blocked_exit_code_1(capsys, tmp_path):
    from hermes_education.demo import DEMO_DIR
    code, out, _ = run_cli(capsys, "solve", _statement(), "--provider", "replay", "--replay-dir",
                           str(DEMO_DIR / DEMO), "--answer", "C", "--id", "cli2", "--no-render", "--json",
                           "--quiet", "--attempts", "2", "--out", str(tmp_path))
    assert code == 1 and json.loads(out)["status"] == "blocked"


def test_cli_solve_with_unreachable_llm_exit_code_4(capsys, tmp_path):
    code, _, err = run_cli(capsys, "solve", _statement(), "--provider", "ollama", "--base-url",
                           "http://127.0.0.1:9", "--no-render", "--quiet", "--out", str(tmp_path))
    assert code == 4 and "hme doctor" in err


def test_cli_solve_without_question_is_usage_error(capsys):
    code, _, err = run_cli(capsys, "solve")
    assert code == 2 and "Informe a questão" in err


def test_cli_doctor_reports_fake_llm(capsys, fake_llm):
    code, out, _ = run_cli(capsys, "doctor", "--provider", "ollama", "--base-url", fake_llm.url, "--model", "qwen3:8b")
    assert code == 0 and "Manim" in out
