"""Renderização de verdade com o Manim (lenta; roda uma demo e o spec que usa todos os recursos)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import needs_render
from hermes_education.demo import run_demo
from hermes_education.pipeline.runner import PipelineOptions
from hermes_education.renderer import render_spec

pytestmark = [pytest.mark.render, needs_render]
ROOT = Path(__file__).resolve().parents[1]


def test_demo_renders_a_valid_video(tmp_path):
    result = run_demo("area-hectare", PipelineOptions(out_dir=tmp_path, storyboard=True))
    assert result.status == "completed" and result.video and result.video.exists()
    probe = result.render.probe
    assert probe["width"] >= 854 and probe["duration"] > 20
    assert result.render.issues == []          # nenhum elemento fora da tela, sobreposto ou estourando a região
    assert result.render.storyboard and result.render.storyboard.exists()
    checks = json.loads((result.out_dir / "render-checks.json").read_text(encoding="utf-8"))
    assert checks["ok"] is True and checks["step_marks"]


def test_full_feature_spec_renders_without_layout_issues(tmp_path):
    spec = json.loads((ROOT / "examples" / "full-features.animation-spec.json").read_text(encoding="utf-8"))
    rendered = render_spec(spec, tmp_path)
    assert rendered.video.exists() and rendered.ok
