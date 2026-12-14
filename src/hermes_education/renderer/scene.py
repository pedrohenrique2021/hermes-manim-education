"""``SpecScene``: uma única cena Manim que executa um AnimationSpec validado.

O modelo nunca escreve código Manim. Cada tipo de elemento e cada ação do JSON é mapeado
aqui para chamadas conhecidas; o que não está na allowlist nem chega a este módulo
(``renderer.spec`` rejeita antes).
"""

from __future__ import annotations

import math
import textwrap
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np
from manim import (
    DOWN, LEFT, RIGHT, UL, UP, UR, DL, DR, ORIGIN,
    AnimationGroup, Arc, Arrow, Axes, Brace, Circle, Circumscribe, Create, DashedLine, Dot, FadeIn, FadeOut,
    GrowArrow, GrowFromCenter, GrowFromEdge, Indicate, LaggedStart, Line, MathTex, NumberLine, Polygon,
    Rectangle, ReplacementTransform, Scene, Square, Succession, SurroundingRectangle, TexTemplate, Text,
    VGroup, Write,
)

from ..pipeline.visual_hints import nice_step
from ..safe_math import fmt_number, latex_to_unicode, sample_range, to_callable, with_unit
from . import layout
from .theme import THEME, Theme

_FONT_CANDIDATES = ("DejaVu Sans", "Liberation Sans", "Noto Sans", "Arial")


def pick_font() -> str | None:
    try:
        import manimpango

        available = set(manimpango.list_fonts())
    except Exception:  # noqa: BLE001 - sem fontes listáveis: deixa o Pango escolher
        return None
    for name in _FONT_CANDIDATES:
        if name in available:
            return name
    return None


FONT = pick_font()


def _tex_template() -> TexTemplate:
    template = TexTemplate()
    template.preamble = "\\usepackage{amsmath}\n\\usepackage{amssymb}\n"
    return template


@dataclass
class Built:
    mob: Any
    kind: str
    role: str
    extra: dict[str, Any] = field(default_factory=dict)


class SpecScene(Scene):
    def __init__(self, spec: dict[str, Any], *, theme: Theme = THEME, math_mode: str = "text", **kwargs: Any):
        super().__init__(**kwargs)
        self.spec = spec
        self.theme = theme
        self.math_mode = math_mode if math_mode in ("latex", "text") else "text"
        self._tex = _tex_template() if self.math_mode == "latex" else None
        self.issues: list[dict[str, Any]] = []
        self.warnings: list[str] = []
        self.step_marks: list[tuple[str, float]] = []
        self._persistent: VGroup | None = None
        self._caption: Any = None

    # ------------------------------------------------------------------ utilidades
    def _issue(self, step_id: str, element: str, issue: str, **info: Any) -> None:
        self.issues.append({"step": step_id, "element": element, "issue": issue, **info})

    def _text(self, content: str, role: str = "neutral", size: int | None = None, color: str | None = None) -> Any:
        kwargs: dict[str, Any] = {"font_size": size or self.theme.text_font, "color": color or self.theme.color(role)}
        if FONT:
            kwargs["font"] = FONT
        lines = [line for line in content.split("\n") if line.strip()]
        if len(lines) > 1:  # várias linhas: uma Text por linha, centralizadas
            group = VGroup(*[Text(line, **kwargs) for line in lines])
            group.arrange(DOWN, buff=0.12 * kwargs["font_size"] / 30)
            return group
        return Text(content.strip() or " ", **kwargs)

    def _math(self, latex: str, role: str) -> Any:
        color = self.theme.color(role)
        if self.math_mode == "latex":
            try:
                return MathTex(latex, font_size=self.theme.math_font, color=color, tex_template=self._tex)
            except Exception as exc:  # noqa: BLE001 - falha do LaTeX: cai para texto unicode
                self.warnings.append(f"LaTeX falhou para {latex!r} ({type(exc).__name__}); usei texto.")
        return self._text(latex_to_unicode(latex), role, size=self.theme.text_font + 6)

    def _with_role_box(self, mob: Any, role: str) -> Any:
        """Resposta e erro comum ganham uma moldura: a cor nunca é o único sinal."""
        if role not in ("answer", "common_error"):
            return mob
        box = SurroundingRectangle(mob, color=self.theme.color(role), buff=0.22, corner_radius=0.12, stroke_width=3)
        group = VGroup(mob, box)
        group._hme_text, group._hme_box = mob, box  # type: ignore[attr-defined]
        return group

    @staticmethod
    def _clamp(value: float | None, low: float, high: float, default: float) -> float:
        return min(max(default if value is None else float(value), low), high)

    # ------------------------------------------------------------------ cena
    def construct(self) -> None:
        self.camera.background_color = self.theme.background
        band = self._context_band()
        self._persistent = band
        self.play(FadeIn(band), run_time=0.8)
        for number, step in enumerate(self.spec["steps"]):
            self._run_step(number, step)
        self.wait(1.5)

    def _context_band(self) -> VGroup:
        context = self.spec["persistent_context"]
        summary = " ".join((context.get("summary") or context["text"]).split())
        lines = textwrap.wrap(summary, width=112)
        if len(lines) > 3:
            lines = lines[:3]
            lines[-1] = lines[-1].rstrip(".,;") + "…"
        mob = self._text("\n".join(lines), size=self.theme.context_font, color=self.theme.muted)
        factor = layout.fit(mob, layout.CONTEXT)
        if factor < 0.6:
            self.warnings.append(f"Enunciado reduzido a {factor:.0%} para caber na faixa fixa.")
        rule = Line([-6.75, layout.CONTEXT.y0 - 0.03, 0], [6.75, layout.CONTEXT.y0 - 0.03, 0],
                    color=self.theme.grid, stroke_width=2)
        if not layout.inside_frame(mob):
            self._issue("-", "context", "outside_frame")
        return VGroup(mob, rule)

    # ------------------------------------------------------------------ passos
    def _run_step(self, number: int, step: dict[str, Any]) -> None:
        sid = step["step_id"]
        leaving = [m for m in self.mobjects if m is not self._persistent]
        if leaving:
            self.play(*[FadeOut(m) for m in leaving], run_time=0.5)
        self._caption = None

        title = self._text(f"{number}. {step['title']}" if number else step["title"],
                           size=self.theme.title_font, color="#CBD5E1")
        factor = layout.fit(title, layout.TITLE)
        if factor < 0.6:
            self.warnings.append(f"Passo {sid}: título reduzido a {factor:.0%}.")
        self.play(FadeIn(title, shift=UP * 0.15), run_time=0.5)

        built, targets = self._build_step(step)
        new_chars = sum(len(e.get("content") or e.get("latex") or "") for e in step["elements"] if e["type"] in ("text", "math"))
        for action in step["actions"]:
            self._run_action(sid, action, built)
        reading = self._clamp(self.theme.seconds_per_char * new_chars, self.theme.min_step_wait, self.theme.max_step_wait, 1.5)
        self.wait(max(float(step.get("wait_seconds") or 0), reading))
        self.step_marks.append((sid, float(self.renderer.time)))

    def _build_step(self, step: dict[str, Any]) -> tuple[dict[str, Built], set[str]]:
        sid = step["step_id"]
        elements = step["elements"]
        targets = {t for a in step["actions"] if a["action"] == "transform" for t in (a.get("to_ids") or [])}
        built: dict[str, Built] = {}
        ctx: dict[str, Any] = {"axes": None, "graph": None}

        stack: list[Built] = []
        spatial: list[Built] = []
        for el in elements:
            if el["type"] == "brace":
                continue
            item = self._build_element(el, ctx, built)
            built[el["id"]] = item
            if el["id"] in targets:
                continue
            (stack if el["type"] in ("text", "math") else spatial).append(item)

        stack_group = VGroup(*[b.mob for b in stack]) if stack else None
        free = [b.mob for b in spatial if b.kind in ("table", "diagram")]
        anchored = [b.mob for b in spatial if b.kind not in ("table", "diagram")]
        if free and anchored:
            visual_group = VGroup(VGroup(*anchored), *free)
            visual_group.arrange(DOWN, buff=0.5)
        elif len(free) > 1:
            visual_group = VGroup(*free)
            visual_group.arrange(DOWN, buff=0.5)
        else:
            visual_group = VGroup(*[b.mob for b in spatial]) if spatial else None
        if stack_group is not None:
            stack_group.arrange(DOWN, buff=0.4)
        if stack_group is not None and visual_group is not None:
            text_box, visual_box = layout.TEXT_WITH_VISUAL, layout.VISUAL_WITH_TEXT
        else:
            text_box = visual_box = layout.MAIN
        if stack_group is not None:
            factor = layout.fit(stack_group, text_box)
            if factor < 0.55:
                self.warnings.append(f"Passo {sid}: texto reduzido a {factor:.0%} para caber.")
        if visual_group is not None:
            layout.fit(visual_group, visual_box, max_scale=1.6)

        for el in elements:  # chaves (braces) dependem da geometria final do alvo
            if el["type"] == "brace":
                built[el["id"]] = self._build_brace(el, built)

        self._audit(sid, built, targets, stack_group, visual_group)
        return built, targets

    def _audit(self, sid: str, built: dict[str, Built], targets: set[str],
               stack_group: Any, visual_group: Any) -> None:
        for eid, item in built.items():
            if eid in targets:
                continue
            if not layout.inside_frame(item.mob):
                self._issue(sid, eid, "outside_frame", bbox=[round(v, 2) for v in layout.bbox(item.mob)])
        for name, group in (("texto", stack_group), ("visual", visual_group)):
            if group is None:
                continue
            x0, x1, y0, y1 = layout.bbox(group)
            if y1 > layout.MAIN.y1 + 0.2 or y0 < layout.MAIN.y0 - 0.2:
                self._issue(sid, name, "region_overflow", bbox=[round(v, 2) for v in (x0, x1, y0, y1)])
        if stack_group is not None and visual_group is not None:
            area = layout.overlap_area(layout.bbox(stack_group), layout.bbox(visual_group))
            if area > 0.02:
                self._issue(sid, "texto/visual", "overlap", area=round(area, 2))

    # ------------------------------------------------------------------ elementos
    def _pos(self, ctx: dict[str, Any], xy: Any) -> np.ndarray:
        axes = ctx["axes"]
        x, y = float(xy[0]), float(xy[1])
        return np.array(axes.c2p(x, y)) if axes is not None else np.array([x, y, 0.0])

    def _build_element(self, el: dict[str, Any], ctx: dict[str, Any], built: dict[str, Built]) -> Built:
        kind, role = el["type"], el.get("role") or "neutral"
        color = self.theme.color(role)
        data = el.get("data") or {}
        label = el.get("label")

        if kind == "text":
            return Built(self._with_role_box(self._text(el["content"], role), role), kind, role)
        if kind == "math":
            return Built(self._with_role_box(self._math(el["latex"], role), role), kind, role)
        if kind == "axes":
            group = self._build_axes(data)
            ctx["axes"], ctx["axes_data"] = group._hme_axes, data
            return Built(group, kind, role)
        if kind == "function_graph":
            fn = to_callable(el["content"])
            ctx["graph"] = {"fn": fn, "x_range": data["x_range"]}
            return Built(self._build_graph(ctx, fn, data["x_range"], color), kind, role)
        if kind == "point":
            return Built(self._build_point(el, ctx, color), kind, role)

        if kind in ("line", "segment"):
            shape = Line(self._pos(ctx, data["start"]), self._pos(ctx, data["end"]), color=color, stroke_width=4)
        elif kind == "vector":
            shape = Arrow(self._pos(ctx, data["start"]), self._pos(ctx, data["end"]), buff=0, color=color, stroke_width=5)
        elif kind == "circle":
            center = el.get("coordinates") or data["center"]
            radius = float(data["radius"])
            if ctx["axes"] is not None:
                radius = abs(ctx["axes"].c2p(radius, 0)[0] - ctx["axes"].c2p(0, 0)[0])
            shape = Circle(radius=radius, color=color, stroke_width=4, fill_opacity=0.12, fill_color=color)
            shape.move_to(self._pos(ctx, center))
        elif kind == "polygon":
            shape = Polygon(*[self._pos(ctx, v) for v in data["vertices"]], color=color, stroke_width=4,
                            fill_opacity=0.12, fill_color=color)
        elif kind == "table":
            return Built(self._build_table(data, color), kind, role)
        elif kind == "diagram":
            group, build = _TEMPLATES[data["template"]](data.get("params") or {}, self.theme, self._text)
            return Built(group, kind, role, {"build": build})
        else:  # pragma: no cover - a allowlist do spec impede
            raise ValueError(f"Tipo de elemento não suportado: {kind}")

        if label:
            tag = self._text(label, size=self.theme.small_font, color=color)
            tag.next_to(shape, UP if kind != "polygon" else ORIGIN, buff=0.15)
            if kind == "polygon":
                tag.move_to(shape.get_center())
            return Built(VGroup(shape, tag), kind, role)
        return Built(VGroup(shape), kind, role)

    def _build_axes(self, data: dict[str, Any]) -> VGroup:
        x0, x1, xs = data["x_range"]
        y0, y1, ys = data["y_range"]
        axes = Axes(x_range=[x0, x1, xs], y_range=[y0, y1, ys], x_length=7.0, y_length=4.0, tips=False,
                    axis_config={"color": self.theme.muted, "include_numbers": False, "stroke_width": 2.5})
        parts: list[Any] = [axes]

        def ticks(low: float, high: float, step: float) -> list[float]:
            first = math.ceil(low / step - 1e-9) * step
            return [round(first + i * step, 10) for i in range(int((high - first) / step + 1e-9) + 1)]

        for value in ticks(x0, x1, xs):
            if abs(value) < 1e-9 and x0 < 0 < x1 and y0 <= 0 <= y1:
                continue
            tick = self._text(fmt_number(value), size=self.theme.small_font - 4, color=self.theme.muted)
            tick.next_to(axes.x_axis.n2p(value), DOWN, buff=0.14)
            parts.append(tick)
        for value in ticks(y0, y1, ys):
            tick = self._text(fmt_number(value), size=self.theme.small_font - 4, color=self.theme.muted)
            tick.next_to(axes.y_axis.n2p(value), LEFT, buff=0.14)
            parts.append(tick)
        x_label = self._text(str(data.get("x_label") or "x"), size=self.theme.small_font, color=self.theme.muted)
        x_label.next_to(axes.c2p(x1, y0 if y0 > 0 or y1 < 0 else 0), UR, buff=0.12)
        y_label = self._text(str(data.get("y_label") or "y"), size=self.theme.small_font, color=self.theme.muted)
        y_label.next_to(axes.c2p(x0 if x0 > 0 or x1 < 0 else 0, y1), UR, buff=0.12)
        parts += [x_label, y_label]
        group = VGroup(*parts)
        group._hme_axes = axes  # type: ignore[attr-defined]
        return group

    def _build_graph(self, ctx: dict[str, Any], fn: Callable[[float], float], x_range: list[float], color: str) -> VGroup:
        axes, data = ctx["axes"], ctx["axes_data"]
        y_low, y_high = data["y_range"][0], data["y_range"][1]
        x_low, x_high = float(x_range[0]), float(x_range[1])
        samples = 400
        xs = [x_low + (x_high - x_low) * i / samples for i in range(samples + 1)]
        ok = [math.isfinite(fn(x)) and y_low - 1e-9 <= fn(x) <= y_high + 1e-9 for x in xs]
        segments: list[tuple[float, float]] = []
        start = None
        for i, flag in enumerate(ok + [False]):
            if flag and start is None:
                start = i
            elif not flag and start is not None:
                if i - 1 > start:
                    segments.append((xs[start], xs[i - 1]))
                start = None
        if not segments:
            raise ValueError("A função não aparece dentro do intervalo y do gráfico.")
        graphs = [axes.plot(fn, x_range=[a, b, (b - a) / 200], color=color, stroke_width=5, use_smoothing=False)
                  for a, b in segments]
        return VGroup(*graphs)

    def _build_point(self, el: dict[str, Any], ctx: dict[str, Any], color: str) -> VGroup:
        position = self._pos(ctx, el["coordinates"])
        dot = Dot(position, color=color, radius=0.1)
        parts: list[Any] = [dot]
        group = VGroup(dot)
        if el.get("label"):
            tag = self._text(el["label"], size=self.theme.small_font, color=color)
            direction = self._label_direction(el["coordinates"], ctx)
            tag.next_to(dot, direction, buff=0.14)
            parts.append(tag)
            group = VGroup(*parts)
            group._hme_label = tag  # type: ignore[attr-defined]
        group._hme_dot = dot  # type: ignore[attr-defined]
        return group

    def _label_direction(self, xy: Any, ctx: dict[str, Any]) -> np.ndarray:
        """Escolhe de que lado do ponto o rótulo cabe sem cobrir a curva."""
        graph, data = ctx.get("graph"), ctx.get("axes_data")
        if not graph or not data:
            return UR
        fn, x, y = graph["fn"], float(xy[0]), float(xy[1])
        x_low, x_high = graph["x_range"]
        h = (x_high - x_low) / 200
        slope = (fn(x + h) - fn(x - h)) / (2 * h)
        curvature = fn(x + h) - 2 * fn(x) + fn(x - h)
        y_span = data["y_range"][1] - data["y_range"][0]
        x_span = data["x_range"][1] - data["x_range"][0]
        flat = abs(slope) * x_span / y_span < 0.25
        if flat:
            return DOWN if curvature > 0 else UP
        near_right = (x - data["x_range"][0]) / x_span > 0.7
        if slope > 0:
            return UL
        return UL if near_right else UR

    def _build_table(self, data: dict[str, Any], color: str) -> VGroup:
        rows = data["rows"]
        n_rows, n_cols = len(rows), max(len(r) for r in rows)
        cells = []
        for r in rows:
            for c in range(n_cols):
                cells.append(self._text(str(r[c]) if c < len(r) else "", size=self.theme.small_font + 4, color=color))
        grid = VGroup(*cells).arrange_in_grid(rows=n_rows, cols=n_cols, buff=(0.7, 0.45))
        frame = SurroundingRectangle(grid, color=self.theme.muted, buff=0.3, stroke_width=2)
        lines = VGroup(frame)
        for i in range(1, n_rows):
            above, below = cells[(i - 1) * n_cols], cells[i * n_cols]
            y = (above.get_bottom()[1] + below.get_top()[1]) / 2
            lines.add(Line([frame.get_left()[0], y, 0], [frame.get_right()[0], y, 0], color=self.theme.grid, stroke_width=2))
        for j in range(1, n_cols):
            left, right = cells[j - 1], cells[j]
            x = (left.get_right()[0] + right.get_left()[0]) / 2
            lines.add(Line([x, frame.get_bottom()[1], 0], [x, frame.get_top()[1], 0], color=self.theme.grid, stroke_width=2))
        return VGroup(grid, lines)

    def _build_brace(self, el: dict[str, Any], built: dict[str, Built]) -> Built:
        data = el.get("data") or {}
        target = built[data["target_id"]].mob
        direction = {"UP": UP, "DOWN": DOWN, "LEFT": LEFT, "RIGHT": RIGHT}.get(str(data.get("direction", "DOWN")).upper(), DOWN)
        role = el.get("role") or "neutral"
        brace = Brace(target, direction, buff=0.12, color=self.theme.color(role))
        parts: list[Any] = [brace]
        text = data.get("text") or el.get("label")
        if text:
            tag = self._text(str(text), size=self.theme.small_font, color=self.theme.color(role))
            tag.next_to(brace, direction, buff=0.12)
            parts.append(tag)
        return Built(VGroup(*parts), "brace", role)

    # ------------------------------------------------------------------ ações
    def _run_action(self, sid: str, action: dict[str, Any], built: dict[str, Built]) -> None:
        name = action["action"]
        theme = self.theme
        duration = self._clamp(action.get("duration_seconds"), theme.min_action, theme.max_action, 1.0)
        if name == "wait":
            self.wait(duration)
            return

        extra: list[Any] = []
        explanation = action.get("explanation")
        reading_extra = 0.0
        if explanation:
            new_caption = self._make_caption(sid, explanation)
            if self._caption is not None:
                extra.append(FadeOut(self._caption, run_time=0.4))
            extra.append(FadeIn(new_caption, run_time=0.5))
            self._caption = new_caption
            reading_extra = self._clamp(0.04 * len(explanation) - duration, 0.0, 3.5, 0.0)

        animation = self._make_animation(sid, name, action, built, duration)
        self.play(animation, *extra)
        if reading_extra > 0:
            self.wait(reading_extra)

    def _make_caption(self, sid: str, text: str) -> Any:
        wrapped = "\n".join(textwrap.wrap(" ".join(text.split()), width=96)[:3])
        caption = self._text(wrapped, size=self.theme.caption_font, color=self.theme.muted)
        factor = layout.fit(caption, layout.CAPTION)
        if factor < 0.6:
            self.warnings.append(f"Passo {sid}: legenda reduzida a {factor:.0%}.")
        if not layout.inside_frame(caption):
            self._issue(sid, "legenda", "outside_frame")
        return caption

    def _make_animation(self, sid: str, name: str, action: dict[str, Any], built: dict[str, Built], rt: float) -> Any:
        theme = self.theme
        ids = list(action.get("target_ids") or [])
        items = [built[i] for i in ids]
        group = VGroup(*[b.mob for b in items]) if items else None

        if name == "transform":
            src = VGroup(*[built[i].mob for i in action["from_ids"]])
            dst = VGroup(*[built[i].mob for i in action["to_ids"]])
            dst.move_to(src.get_center())
            if dst.width > layout.MAIN.width:
                dst.scale(layout.MAIN.width / dst.width)
            if not layout.inside_frame(dst):
                self._issue(sid, ",".join(action["to_ids"]), "outside_frame", bbox=[round(v, 2) for v in layout.bbox(dst)])
            return ReplacementTransform(src, dst, run_time=rt)
        if name in ("write", "create"):
            return AnimationGroup(*[self._reveal(b, rt) for b in items], lag_ratio=0.3, run_time=rt)
        if name == "fade_in":
            return FadeIn(group, shift=UP * 0.15, run_time=rt)
        if name == "fade_out":
            return FadeOut(group, run_time=rt)
        if name == "indicate":
            return AnimationGroup(*[Indicate(b.mob, color=theme.change, run_time=rt) for b in items], run_time=rt)
        if name == "circumscribe":
            return AnimationGroup(*[Circumscribe(b.mob, color=theme.change, run_time=rt) for b in items], run_time=rt)
        if name == "plot":
            return AnimationGroup(*[Create(b.mob, run_time=rt) for b in items], run_time=rt)
        if name == "mark":
            return AnimationGroup(*[self._mark(b, rt) for b in items], lag_ratio=0.3, run_time=rt)
        if name == "build":
            return AnimationGroup(*[b.extra["build"](rt) for b in items], run_time=rt)
        if name == "move_to":
            destination = action["destination"]
            moves = []
            for b in items:
                if destination.get("next_to"):
                    anchor = built[destination["next_to"]].mob
                    direction = {"UP": UP, "DOWN": DOWN, "LEFT": LEFT, "RIGHT": RIGHT}[destination.get("direction", "RIGHT")]
                    moves.append(b.mob.animate(run_time=rt).next_to(anchor, direction, buff=0.3))
                else:
                    moves.append(b.mob.animate(run_time=rt).move_to([destination.get("x", 0), destination.get("y", 0), 0]))
            return AnimationGroup(*moves, run_time=rt)
        raise ValueError(f"Ação não suportada: {name}")  # pragma: no cover

    def _reveal(self, item: Built, rt: float) -> Any:
        mob = item.mob
        if hasattr(mob, "_hme_text"):
            return AnimationGroup(Write(mob._hme_text, run_time=rt), Create(mob._hme_box, run_time=rt), lag_ratio=0.4, run_time=rt)
        if item.kind in ("text", "math"):
            return Write(mob, run_time=rt)
        return Create(mob, run_time=rt)

    def _mark(self, item: Built, rt: float) -> Any:
        mob = item.mob
        parts = [GrowFromCenter(mob._hme_dot, run_time=rt)] if hasattr(mob, "_hme_dot") else [FadeIn(mob, run_time=rt)]
        if hasattr(mob, "_hme_label"):
            parts.append(FadeIn(mob._hme_label, run_time=rt))
        return AnimationGroup(*parts, lag_ratio=0.3, run_time=rt)


# ======================================================================================
# Diagramas (templates): cada um devolve (VGroup, build(run_time) -> Animation)
# ======================================================================================
TextFactory = Callable[..., Any]


def _tpl_unit_square_grid(p: dict[str, Any], th: Theme, text: TextFactory) -> tuple[VGroup, Callable[[float], Any]]:
    n = int(p.get("n", 10))
    side = 3.4
    cell = side / n
    outline = Square(side_length=side, color=th.given, stroke_width=4)
    top_left = outline.get_corner(UL)
    cells = VGroup(*[
        Square(side_length=cell, stroke_width=1, stroke_color=th.grid, fill_color=th.given, fill_opacity=0.14)
        .move_to(top_left + RIGHT * (j + 0.5) * cell + DOWN * (i + 0.5) * cell)
        for i in range(n) for j in range(n)])
    highlight = cells[n - 1]
    highlight.set_fill(th.change, opacity=0.9)

    labels: list[Any] = []
    if p.get("outer_label"):
        bottom = Brace(outline, DOWN, buff=0.12, color=th.muted)
        bottom_text = text(str(p["outer_label"]), size=th.small_font + 2, color=th.muted).next_to(bottom, DOWN, buff=0.1)
        left = Brace(outline, LEFT, buff=0.12, color=th.muted)
        left_text = text(str(p["outer_label"]), size=th.small_font + 2, color=th.muted).next_to(left, LEFT, buff=0.1)
        labels += [bottom, bottom_text, left, left_text]
        anchor = bottom_text
    else:
        anchor = outline
    arrow = None
    if p.get("cell_label"):
        tag = text("\n".join(textwrap.wrap(str(p["cell_label"]), 18)), size=th.small_font + 2, color=th.change)
        tag.next_to(outline, RIGHT, buff=0.9).align_to(outline, UP)
        arrow = Arrow(tag.get_left() + LEFT * 0.05, highlight.get_center(), buff=0.12, color=th.change, stroke_width=4)
        labels += [tag, arrow]
    total = None
    if p.get("total_label"):
        total = text(str(p["total_label"]), size=th.small_font + 6, color=th.answer).next_to(anchor, DOWN, buff=0.3)
        labels.append(total)

    group = VGroup(outline, cells, *labels)

    def build(rt: float) -> Any:
        steps = [Create(outline, run_time=rt * 0.25),
                 LaggedStart(*[FadeIn(c) for c in cells], lag_ratio=0.015, run_time=rt * 0.45)]
        rest = [FadeIn(m) if not isinstance(m, Arrow) else GrowArrow(m) for m in labels]
        steps.append(AnimationGroup(*rest, lag_ratio=0.2, run_time=rt * 0.3))
        return Succession(*steps)

    return group, build


def _tpl_number_line(p: dict[str, Any], th: Theme, text: TextFactory) -> tuple[VGroup, Callable[[float], Any]]:
    low, high, step = (float(v) for v in p["range"])
    line = NumberLine(x_range=[low, high, step], length=10.0, include_numbers=False, include_tip=False,
                      color=th.muted, stroke_width=3)
    tick_values = [low + i * step for i in range(int((high - low) / step + 1e-9) + 1)]
    if len(tick_values) > 14:
        stride = math.ceil(len(tick_values) / 14)
        tick_values = tick_values[::stride]
    ticks = VGroup(*[text(fmt_number(v), size=th.small_font - 2, color=th.muted).next_to(line.n2p(v), DOWN, buff=0.18)
                     for v in tick_values])
    marks = VGroup()
    for mark in p.get("marks") or []:
        point = line.n2p(float(mark["value"]))
        dot = Dot(point, color=th.answer, radius=0.12)
        tag = text(str(mark.get("label") or fmt_number(float(mark["value"]))), size=th.small_font + 2, color=th.answer)
        tag.next_to(dot, UP, buff=0.25)
        marks.add(VGroup(dot, tag))
    group = VGroup(line, ticks, marks)

    def build(rt: float) -> Any:
        parts = [Create(line, run_time=rt * 0.4), FadeIn(ticks, run_time=rt * 0.2)]
        if len(marks):
            parts.append(LaggedStart(*[GrowFromCenter(m) for m in marks], lag_ratio=0.4, run_time=rt * 0.4))
        return Succession(*parts)

    return group, build


def _tpl_bar_chart(p: dict[str, Any], th: Theme, text: TextFactory) -> tuple[VGroup, Callable[[float], Any]]:
    labels, values = p["labels"], [float(v) for v in p["values"]]
    highlight = p.get("highlight_index")
    unit = str(p.get("unit") or "")
    top = 3.0
    bars, names, amounts = VGroup(), VGroup(), VGroup()
    for i, value in enumerate(values):
        colour = th.answer if i == highlight else th.given
        bar = Rectangle(width=1.1, height=max(value / max(values) * top, 0.06), color=colour, fill_color=colour,
                        fill_opacity=0.8, stroke_width=2)
        bars.add(bar)
    bars.arrange(RIGHT, buff=0.55, aligned_edge=DOWN)
    for i, (bar, label, value) in enumerate(zip(bars, labels, values)):
        colour = th.answer if i == highlight else th.given
        names.add(text(str(label), size=th.small_font + 2, color=th.neutral).next_to(bar, DOWN, buff=0.15))
        amount = with_unit(fmt_number(value), unit)
        amounts.add(text(amount, size=th.small_font + 2, color=colour).next_to(bar, UP, buff=0.12))
    baseline = Line(bars.get_corner(DL) + LEFT * 0.4, bars.get_corner(DR) + RIGHT * 0.4, color=th.muted, stroke_width=3)
    group = VGroup(baseline, bars, names, amounts)

    def build(rt: float) -> Any:
        return Succession(
            Create(baseline, run_time=rt * 0.2),
            LaggedStart(*[GrowFromEdge(b, DOWN) for b in bars], lag_ratio=0.35, run_time=rt * 0.5),
            AnimationGroup(FadeIn(names), FadeIn(amounts), run_time=rt * 0.3),
        )

    return group, build


def _tpl_inclined_plane(p: dict[str, Any], th: Theme, text: TextFactory) -> tuple[VGroup, Callable[[float], Any]]:
    angle_deg = float(p["angle_deg"])
    forces = list(p.get("forces") or ["peso", "normal"])
    theta = math.radians(angle_deg)
    hyp = 5.0
    base, height = hyp * math.cos(theta), hyp * math.sin(theta)
    a, b, c = np.array([0, 0, 0.0]), np.array([base, 0, 0.0]), np.array([base, height, 0.0])
    plane = Polygon(a, b, c, color=th.muted, stroke_width=4, fill_color=th.grid, fill_opacity=0.5)
    u = np.array([math.cos(theta), math.sin(theta), 0.0])      # ao longo do plano (subindo)
    n = np.array([-math.sin(theta), math.cos(theta), 0.0])     # normal ao plano
    side = 0.9
    centre = a + u * (hyp * 0.62) + n * (side / 2)
    block = Square(side_length=side, color=th.neutral, fill_color=th.neutral, fill_opacity=0.25, stroke_width=3)
    block.rotate(theta).move_to(centre)
    arc = Arc(radius=0.9, start_angle=0, angle=theta, color=th.change, stroke_width=3, arc_center=a)
    angle_tag = text(f"{angle_deg:g}°", size=th.small_font + 2, color=th.change).move_to(a + np.array([1.35, 0.28, 0]))

    arrows: list[Any] = []

    def force(vector: np.ndarray, label: str, colour: str) -> VGroup:
        end = centre + vector
        shape = Arrow(centre, end, buff=0, color=colour, stroke_width=5)
        tag = text(label, size=th.small_font + 2, color=colour)
        tag.move_to(end + vector / max(np.linalg.norm(vector), 1e-6) * 0.45)
        return VGroup(shape, tag)

    weight = 1.9
    if "peso" in forces:
        arrows.append(force(np.array([0, -weight, 0.0]), "P", th.given))
    if "normal" in forces:
        arrows.append(force(n * weight * math.cos(theta), "N", th.given))
    if "atrito" in forces:
        arrows.append(force(u * 0.9, "Fat", th.common_error))
    if "componentes" in forces:
        arrows.append(force(-u * weight * math.sin(theta), "P·sen θ", th.change))
        arrows.append(force(-n * weight * math.cos(theta), "P·cos θ", th.change))
    group = VGroup(plane, block, arc, angle_tag, *arrows)

    def build(rt: float) -> Any:
        parts = [Create(plane, run_time=rt * 0.25), FadeIn(block, run_time=rt * 0.15),
                 AnimationGroup(Create(arc), FadeIn(angle_tag), run_time=rt * 0.15)]
        if arrows:
            parts.append(LaggedStart(*[FadeIn(a_) for a_ in arrows], lag_ratio=0.5, run_time=rt * 0.45))
        return Succession(*parts)

    return group, build


_TEMPLATES: dict[str, Callable[..., tuple[VGroup, Callable[[float], Any]]]] = {
    "unit_square_grid": _tpl_unit_square_grid,
    "number_line": _tpl_number_line,
    "bar_chart": _tpl_bar_chart,
    "inclined_plane": _tpl_inclined_plane,
}
