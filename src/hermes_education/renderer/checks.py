"""Verificações técnicas do arquivo de vídeo (ffprobe/ffmpeg) e artefatos de revisão."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..errors import RenderError


def have(tool: str) -> bool:
    return shutil.which(tool) is not None


def probe(video: Path) -> dict[str, Any]:
    """Duração, resolução e fps do vídeo."""
    if not have("ffprobe"):
        raise RenderError("ffprobe não encontrado (instale o ffmpeg).")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,r_frame_rate,codec_name:format=duration", "-of", "json", str(video)],
        capture_output=True, text=True, check=False,
    )
    if out.returncode != 0:
        raise RenderError(f"ffprobe falhou: {out.stderr.strip()[:200]}")
    data = json.loads(out.stdout)
    stream = data["streams"][0]
    num, den = (int(x) for x in stream["r_frame_rate"].split("/"))
    return {"duration": float(data["format"]["duration"]), "width": stream["width"], "height": stream["height"],
            "fps": round(num / den, 2) if den else 0.0, "codec": stream["codec_name"]}


def _ffmpeg(*args: str) -> None:
    result = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RenderError(f"ffmpeg falhou: {result.stderr.strip()[:300]}")


def make_thumbnail(video: Path, out: Path, at: float) -> Path:
    _ffmpeg("-ss", f"{max(at, 0):.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out))
    return out


def make_gif(video: Path, out: Path, *, width: int = 640, fps: int = 12) -> Path:
    graph = f"fps={fps},scale={width}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer"
    _ffmpeg("-i", str(video), "-vf", graph, str(out))
    return out


def make_storyboard(video: Path, out: Path, times: list[float], *, columns: int = 3, width: int = 640) -> Path:
    """Uma imagem com um quadro por passo: revisão rápida do vídeo sem assisti-lo."""
    frames_dir = out.parent / f".frames-{out.stem}"
    frames_dir.mkdir(parents=True, exist_ok=True)
    try:
        for i, t in enumerate(times, 1):
            _ffmpeg("-ss", f"{max(t, 0):.2f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={width}:-1",
                    str(frames_dir / f"f{i:02d}.png"))
        rows = (len(times) + columns - 1) // columns
        _ffmpeg("-framerate", "1", "-i", str(frames_dir / "f%02d.png"), "-vf", f"tile={columns}x{rows}:padding=6:color=0x0F172A",
                "-frames:v", "1", str(out))
    finally:
        shutil.rmtree(frames_dir, ignore_errors=True)
    return out
