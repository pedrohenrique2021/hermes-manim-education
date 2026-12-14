"""Renderização de um AnimationSpec para MP4 (mais miniatura, GIF e storyboard opcionais)."""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import RenderError, SpecError
from . import checks
from .spec import check_spec

QUALITIES = {"l": "low_quality", "m": "medium_quality", "h": "high_quality"}


def latex_available() -> bool:
    return checks.have("latex") and checks.have("dvisvgm")


def resolve_math_mode(mode: str) -> str:
    if mode not in ("auto", "latex", "text"):
        raise RenderError(f"math_mode inválido: {mode!r} (use auto, latex ou text).")
    if mode == "latex" and not latex_available():
        raise RenderError("math_mode=latex pede 'latex' e 'dvisvgm' instalados.")
    return ("latex" if latex_available() else "text") if mode == "auto" else mode


@dataclass
class RenderResult:
    video: Path
    duration: float
    probe: dict[str, Any]
    math_mode: str
    issues: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    step_marks: list[tuple[str, float]] = field(default_factory=list)
    thumbnail: Path | None = None
    gif: Path | None = None
    storyboard: Path | None = None

    @property
    def ok(self) -> bool:
        return not self.issues

    def to_dict(self) -> dict[str, Any]:
        return {
            "video": self.video.name, "ok": self.ok, "math_mode": self.math_mode, "probe": self.probe,
            "layout_issues": self.issues, "warnings": self.warnings,
            "step_marks": [{"step": s, "t": round(t, 2)} for s, t in self.step_marks],
            "thumbnail": self.thumbnail.name if self.thumbnail else None,
            "gif": self.gif.name if self.gif else None,
            "storyboard": self.storyboard.name if self.storyboard else None,
        }


def render_spec(
    spec: dict[str, Any],
    out_dir: str | Path,
    *,
    quality: str = "l",
    math_mode: str = "auto",
    thumbnail: bool = True,
    gif: bool = False,
    storyboard: bool = False,
) -> RenderResult:
    errors, spec_warnings = check_spec(spec)
    if errors:
        raise SpecError("Especificação inválida:\n- " + "\n- ".join(errors[:15]))
    if quality not in QUALITIES:
        raise RenderError(f"Qualidade inválida: {quality!r} (use l, m ou h).")
    if not checks.have("ffmpeg"):
        raise RenderError("ffmpeg não encontrado. Instale-o ou use a imagem Docker do projeto.")
    mode = resolve_math_mode(math_mode)

    from manim import tempconfig  # import tardio: só quem renderiza paga o custo

    from .scene import SpecScene

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    name = spec["scene"]["id"]
    with tempfile.TemporaryDirectory(prefix="hme-") as tmp:
        settings = {
            "media_dir": tmp, "quality": QUALITIES[quality], "disable_caching": True, "verbosity": "ERROR",
            "progress_bar": "none", "preview": False, "output_file": name, "write_to_movie": True,
            "save_last_frame": False,
        }
        try:
            with tempconfig(settings):
                scene = SpecScene(spec, math_mode=mode)
                scene.render()
                produced = Path(scene.renderer.file_writer.movie_file_path)
        except Exception as exc:  # noqa: BLE001 - qualquer falha do Manim vira RenderError
            raise RenderError(f"O Manim falhou: {type(exc).__name__}: {exc}") from exc
        if not produced.exists():
            raise RenderError("O Manim terminou sem gerar o vídeo.")
        video = out / f"{name}.mp4"
        shutil.copyfile(produced, video)

    info = checks.probe(video)
    result = RenderResult(video=video, duration=info["duration"], probe=info, math_mode=mode, issues=list(scene.issues),
                          warnings=spec_warnings + list(scene.warnings), step_marks=list(scene.step_marks))
    expected = float(scene.renderer.time)
    if abs(info["duration"] - expected) > 1.0:
        result.issues.append({"step": "-", "element": "video", "issue": "duration_mismatch",
                              "expected": round(expected, 2), "got": round(info["duration"], 2)})
    if thumbnail and scene.step_marks:
        result.thumbnail = checks.make_thumbnail(video, out / f"{name}.png", scene.step_marks[-2 if len(scene.step_marks) > 1 else -1][1])
    if gif:
        result.gif = checks.make_gif(video, out / f"{name}.gif")
    if storyboard and scene.step_marks:
        result.storyboard = checks.make_storyboard(video, out / f"{name}-storyboard.png", [t - 0.2 for _, t in scene.step_marks])
    return result
