"""Orquestração do pipeline completo.

    questão ─► intake ─► análise (LLM) ─► resolução (LLM + verificação em código)
            ─► composição (código) ─► validação do spec ─► renderização (Manim) ─► vídeo

Cada artefato é gravado assim que existe (``question.json``, ``analysis.json``,
``solution-plan.json``, ``animation-spec.json``, ``llm-transcript.jsonl``, ``manifest.json``),
então uma execução que falha no meio deixa o rastro do que aconteceu.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from ..errors import HermesEducationError, LLMError, SpecError, StageError
from ..intake import normalize_question
from ..llm.base import LLMClient
from ..renderer import RenderResult, render_spec
from ..renderer.spec import check_spec
from .compose import compose_animation_spec
from .stages import Transcript, analyze, solve

OK_PLAN_STATUS = ("verified", "consistent")


@dataclass
class PipelineOptions:
    out_dir: Path = Path("output")
    quality: str = "l"
    math_mode: str = "auto"
    attempts: int = 3
    allow_unverified: bool = False
    render: bool = True
    gif: bool = False
    storyboard: bool = False
    progress: Callable[[str], None] | None = None


@dataclass
class PipelineResult:
    status: str                       # completed | blocked | failed
    out_dir: Path
    manifest: dict[str, Any]
    question: dict[str, Any] | None = None
    analysis: dict[str, Any] | None = None
    plan: dict[str, Any] | None = None
    spec: dict[str, Any] | None = None
    render: RenderResult | None = None
    reason: str | None = None

    @property
    def video(self) -> Path | None:
        return self.render.video if self.render else None


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _transcript_stats(transcript: Transcript, stage: str) -> dict[str, Any]:
    entries = [e for e in transcript.entries if e.get("stage") == stage]
    return {"attempts": len(entries), "seconds": round(sum(e.get("seconds", 0) for e in entries), 2)}


def run_pipeline(
    statement: str,
    client: LLMClient,
    options: PipelineOptions | None = None,
    *,
    question_id: str | None = None,
    subject: str | None = None,
    official_answer: str | None = None,
    source: dict[str, Any] | None = None,
    parse_choices: bool = True,
) -> PipelineResult:
    opts = options or PipelineOptions()
    say = opts.progress or (lambda _msg: None)
    started = time.monotonic()
    transcript = Transcript()

    say("1/5 Normalizando a questão")
    question = normalize_question(statement, question_id=question_id, subject=subject,
                                  official_answer=official_answer, source=source, parse_choices=parse_choices)
    out_dir = Path(opts.out_dir) / question["question_id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / "question.json", question)

    manifest: dict[str, Any] = {
        "schema_version": "1.1", "question_id": question["question_id"], "version": __version__,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": client.name, "model": client.model, "status": "running", "stages": {},
    }
    result = PipelineResult(status="running", out_dir=out_dir, manifest=manifest, question=question)

    def finish(status: str, reason: str | None = None) -> PipelineResult:
        result.status, result.reason = status, reason
        manifest["status"], manifest["reason"] = status, reason
        manifest["seconds"] = round(time.monotonic() - started, 2)
        if transcript.entries:
            with (out_dir / "llm-transcript.jsonl").open("w", encoding="utf-8") as fh:
                for entry in transcript.entries:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        manifest["files"] = sorted({p.name for p in out_dir.iterdir() if p.is_file()} | {"manifest.json"})
        _write_json(out_dir / "manifest.json", manifest)
        return result

    try:
        # ------------------------------------------------------------- análise
        say("2/5 Entendendo a questão (LLM)")
        analysis, warnings = analyze(client, question, attempts=opts.attempts, transcript=transcript)
        result.analysis = analysis
        _write_json(out_dir / "analysis.json", analysis)
        manifest["stages"]["analysis"] = {"status": analysis["status"], "warnings": warnings,
                                          **_transcript_stats(transcript, "analysis")}
        if analysis["status"] != "ready_for_solution" and not opts.allow_unverified:
            issues = analysis["ambiguities"] or ["o modelo marcou a questão como não pronta para resolução"]
            return finish("blocked", "Análise sem condições de seguir: " + "; ".join(issues))

        # ------------------------------------------------------------- solução
        say("3/5 Resolvendo e verificando a conta (LLM + código)")
        plan, info = solve(client, question, analysis, attempts=opts.attempts, transcript=transcript)
        result.plan = plan
        _write_json(out_dir / "solution-plan.json", plan)
        manifest["stages"]["solution"] = {"status": plan["status"], "answer_match": plan["answer_match"],
                                          "matched_choice": plan["matched_choice"], "verification": plan["verification"],
                                          **info, **_transcript_stats(transcript, "solution")}
        if plan["status"] not in OK_PLAN_STATUS and not opts.allow_unverified:
            return finish("blocked", f"Resposta não verificada ({plan['status']}): " + " | ".join(plan["verification"]["details"][-3:]))

        # ------------------------------------------------------------- composição
        say("4/5 Compondo a animação")
        spec = compose_animation_spec(question, analysis, plan)
        errors, spec_warnings = check_spec(spec)
        if errors:
            raise SpecError("Bug interno: o spec composto é inválido:\n- " + "\n- ".join(errors[:8]))
        result.spec = spec
        _write_json(out_dir / "animation-spec.json", spec)
        manifest["stages"]["composition"] = {"steps": len(spec["steps"]),
                                             "elements": sum(len(s["elements"]) for s in spec["steps"]),
                                             "warnings": spec_warnings}

        # ------------------------------------------------------------- vídeo
        if opts.render:
            say("5/5 Renderizando o vídeo (Manim)")
            rendered = render_spec(spec, out_dir, quality=opts.quality, math_mode=opts.math_mode, gif=opts.gif,
                                   storyboard=opts.storyboard)
            result.render = rendered
            manifest["stages"]["render"] = rendered.to_dict()
            _write_json(out_dir / "render-checks.json", rendered.to_dict())
        return finish("completed")
    except (LLMError, StageError, SpecError, HermesEducationError) as exc:
        manifest["error"] = {"type": type(exc).__name__, "message": str(exc),
                             "details": getattr(exc, "errors", None) or []}
        finish("failed", str(exc))
        raise
