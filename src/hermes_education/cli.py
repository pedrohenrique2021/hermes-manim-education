"""Interface de linha de comando: ``hme``.

Códigos de saída: 0 sucesso · 1 bloqueado (resposta não verificada) · 2 uso/validação ·
3 falha de renderização · 4 modelo de linguagem indisponível.
"""

from __future__ import annotations

import argparse
import warnings
import json
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .config import Settings
from .demo import list_demos, load_demo, run_demo
from .errors import HermesEducationError, LLMError, RenderError, SpecError, StageError
from .llm import PROVIDERS, make_client
from .pipeline.runner import PipelineOptions, PipelineResult, run_pipeline
from .renderer import check_spec, render_spec
from .renderer.render import latex_available
from .schemas import validate

# dependências do Manim (pydub) emitem SyntaxWarning ao compilar no Python 3.12; não é problema nosso
warnings.filterwarnings("ignore", category=SyntaxWarning)

EXIT_OK, EXIT_BLOCKED, EXIT_USAGE, EXIT_RENDER, EXIT_LLM = 0, 1, 2, 3, 4
VALIDATE_KINDS = {"input": "question-input", "analysis": "question-analysis", "draft": "solution-draft",
                  "plan": "solution-plan", "spec": "animation-spec"}


def _err(message: str) -> None:
    print(message, file=sys.stderr)


def _answer_text(answer: dict[str, Any]) -> str:
    value, unit = str(answer.get("value") or ""), (answer.get("unit") or "").strip()
    if not unit:
        return value
    return f"{unit} {value}" if unit in ("R$", "US$", "€") else f"{value} {unit}"


def _summary(result: PipelineResult) -> dict[str, Any]:
    plan = result.plan or {}
    answer = plan.get("computed_answer") or {}
    return {
        "status": result.status,
        "reason": result.reason,
        "question_id": result.manifest["question_id"],
        "answer": {"value": answer.get("value"), "unit": answer.get("unit"), "choice": answer.get("choice")} if plan else None,
        "verification": plan.get("status"),
        "video": str(result.video) if result.video else None,
        "storyboard": str(result.render.storyboard) if result.render and result.render.storyboard else None,
        "layout_ok": result.render.ok if result.render else None,
        "out_dir": str(result.out_dir),
    }


def _print_result(result: PipelineResult, as_json: bool) -> int:
    summary = _summary(result)
    if as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    elif result.status == "blocked":
        print(f"✗ Bloqueado: {result.reason}")
        print(f"  Artefatos para revisão: {result.out_dir}")
        print("  (use --allow-unverified para gerar o vídeo mesmo assim, com aviso na tela)")
    else:
        plan = result.plan or {}
        answer = plan.get("computed_answer") or {}
        label = {"verified": "conferida com o gabarito oficial", "consistent": "conta consistente, sem gabarito oficial",
                 "needs_review": "NÃO verificada", "failed": "NÃO verificada (divergência)"}.get(plan.get("status", ""), "")
        choice = f" (alternativa {answer['choice']})" if answer.get("choice") else ""
        print(f"✓ Resposta: {_answer_text(answer)}{choice} — {label}")
        if result.render:
            print(f"✓ Vídeo: {result.render.video}  ({result.render.duration:.0f}s, {result.render.probe['width']}x{result.render.probe['height']})")
            if result.render.storyboard:
                print(f"  Storyboard: {result.render.storyboard}")
            if not result.render.ok:
                print(f"! Atenção: {len(result.render.issues)} problema(s) de layout; veja render-checks.json")
        print(f"  Artefatos: {result.out_dir}")
    if result.status == "blocked":
        return EXIT_BLOCKED
    return EXIT_OK


def _options(args: argparse.Namespace, settings: Settings) -> PipelineOptions:
    return PipelineOptions(
        out_dir=Path(args.out or settings.out_dir), quality=args.quality, math_mode=args.math_mode,
        attempts=getattr(args, "attempts", 3), allow_unverified=getattr(args, "allow_unverified", False),
        render=not getattr(args, "no_render", False), gif=getattr(args, "gif", False),
        storyboard=getattr(args, "storyboard", False),
        progress=None if getattr(args, "quiet", False) else _err,
    )


# ---------------------------------------------------------------------------
# comandos
# ---------------------------------------------------------------------------
def cmd_solve(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    if args.file:
        statement = Path(args.file).read_text(encoding="utf-8") if args.file != "-" else sys.stdin.read()
    elif args.question == "-":
        statement = sys.stdin.read()
    elif args.question:
        statement = args.question
    else:
        _err("Informe a questão (texto), -f ARQUIVO ou '-' para ler da entrada padrão.")
        return EXIT_USAGE
    client = make_client(settings, provider=args.provider, model=args.model, base_url=args.base_url,
                         api_key=args.api_key, replay_dir=args.replay_dir)
    source = None
    if args.exam or args.year or args.number:
        source = {"institution": None, "exam": args.exam, "year": args.year, "phase": None,
                  "question_number": args.number, "url": None, "license": None}
    result = run_pipeline(statement, client, _options(args, settings), question_id=args.id, subject=args.subject,
                          official_answer=args.answer, source=source, parse_choices=not args.no_choices)
    return _print_result(result, args.json)


def cmd_demo(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    names = [args.only] if args.only else list_demos()
    opts = _options(args, settings)
    opts.storyboard = args.storyboard
    worst = EXIT_OK
    summaries = []
    for name in names:
        _err(f"\n=== demo: {name} ===")
        result = run_demo(name, opts)
        code = _print_result(result, args.json and len(names) == 1)
        summaries.append(_summary(result))
        worst = max(worst, code)
    if args.json and len(names) > 1:
        print(json.dumps(summaries, ensure_ascii=False, indent=2))
    return worst


def cmd_render(args: argparse.Namespace) -> int:
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    errors, warnings = check_spec(spec)
    if errors:
        _err("Especificação inválida:\n- " + "\n- ".join(errors))
        return EXIT_USAGE
    for warning in warnings:
        _err(f"aviso: {warning}")
    result = render_spec(spec, Path(args.out or "output"), quality=args.quality, math_mode=args.math_mode,
                         gif=args.gif, storyboard=args.storyboard)
    print(f"✓ Vídeo: {result.video} ({result.duration:.0f}s)")
    if result.issues:
        print(f"! {len(result.issues)} problema(s) de layout: {json.dumps(result.issues, ensure_ascii=False)}")
    return EXIT_OK


def cmd_validate(args: argparse.Namespace) -> int:
    try:
        artifact = json.loads(Path(args.file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _err(f"Não consegui ler {args.file}: {exc}")
        return EXIT_USAGE
    if args.kind == "spec":
        errors, warnings = check_spec(artifact)
        for w in warnings:
            print(f"aviso: {w}")
    else:
        errors = validate(VALIDATE_KINDS[args.kind], artifact)
    if errors:
        print(f"INVÁLIDO ({args.kind}):")
        for e in errors:
            print(f"- {e}")
        return EXIT_USAGE
    print(f"VÁLIDO ({args.kind})")
    return EXIT_OK


def cmd_list_demos(_args: argparse.Namespace) -> int:
    for name in list_demos():
        question = load_demo(name)
        print(f"{name:24} {question['statement'][:78]}")
    return EXIT_OK


def cmd_doctor(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    required_failed = False

    def row(ok: bool | None, label: str, detail: str = "") -> None:
        mark = {True: "✓", False: "✗", None: "!"}[ok]
        print(f" {mark} {label:<28}{detail}")

    print(f"hermes-manim-education {__version__}  ·  Python {platform.python_version()}\n")
    row(sys.version_info >= (3, 10), "Python >= 3.10", platform.python_version())
    try:
        import manim

        row(True, "Manim", manim.__version__)
    except Exception as exc:  # noqa: BLE001
        row(False, "Manim", f"não importa ({exc})")
        required_failed = True
    for tool in ("ffmpeg", "ffprobe"):
        found = shutil.which(tool)
        row(bool(found), tool, found or "não encontrado")
        required_failed = required_failed or not found
    row(True if latex_available() else None, "LaTeX + dvisvgm",
        "fórmulas em LaTeX" if latex_available() else "ausente: as fórmulas saem em texto unicode (funciona, é só menos bonito)")
    try:
        from .renderer.scene import FONT

        row(True, "Fonte", FONT or "padrão do sistema")
    except Exception:  # noqa: BLE001
        row(None, "Fonte", "não foi possível listar")
    print()
    provider = (args.provider or settings.provider)
    try:
        client = make_client(settings, provider=provider, model=args.model, base_url=args.base_url, api_key=args.api_key,
                             replay_dir=args.replay_dir)
        info = client.health()
        row(True, f"LLM ({client.name})", f"{client.model} em {getattr(client, 'base_url', '-')}")
        if not info.get("model_available", True):
            row(None, "Modelo", f"{client.model!r} não está instalado. Instalados: {', '.join(info['models']) or 'nenhum'}")
    except LLMError as exc:
        row(None, f"LLM ({provider})", f"indisponível: {exc}")
        print("   As demos funcionam sem LLM (hme demo). Para questões novas, inicie o Ollama ou configure HME_PROVIDER/HME_BASE_URL.")
    return EXIT_USAGE if required_failed else EXIT_OK


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------
def _add_render_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--quality", choices=("l", "m", "h"), default="l", help="l=480p (rápido) m=720p h=1080p")
    p.add_argument("--math-mode", choices=("auto", "latex", "text"), default="auto")
    p.add_argument("--out", help="pasta de saída (padrão: ./output ou $HME_OUT)")
    p.add_argument("--gif", action="store_true", help="também gera um GIF")
    p.add_argument("--storyboard", action="store_true", help="também gera um PNG com um quadro por passo")


def _add_llm_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--provider", choices=PROVIDERS, help="ollama (padrão), openai (compatível) ou replay")
    p.add_argument("--model", help="nome do modelo (padrão: $HME_MODEL ou qwen3:8b)")
    p.add_argument("--base-url", help="URL do servidor (padrão: http://localhost:11434)")
    p.add_argument("--api-key", help="chave da API (ou $HME_API_KEY)")
    p.add_argument("--replay-dir", help="pasta com analysis.json e solution.json (provedor replay)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hme", description="Resolve questões de vestibular e gera um vídeo explicativo com Manim.")
    parser.add_argument("--version", action="version", version=f"hme {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    s = sub.add_parser("solve", help="resolve uma questão e gera o vídeo")
    s.add_argument("question", nargs="?", help="enunciado (com alternativas) ou '-' para ler da entrada padrão")
    s.add_argument("-f", "--file", help="arquivo com a questão (texto ou LaTeX)")
    s.add_argument("--answer", help="gabarito oficial (letra ou valor); habilita a conferência final")
    s.add_argument("--id", help="identificador da questão (vira o nome da pasta)")
    s.add_argument("--subject", help="matematica ou fisica (opcional)")
    s.add_argument("--exam", help="prova/fonte, ex.: Enem")
    s.add_argument("--year", type=int)
    s.add_argument("--number", help="número da questão na prova")
    s.add_argument("--no-choices", action="store_true", help="não procurar alternativas no texto")
    s.add_argument("--attempts", type=int, default=3, help="tentativas por etapa com o modelo (padrão: 3)")
    s.add_argument("--allow-unverified", action="store_true", help="gera o vídeo mesmo sem verificação (com aviso na tela)")
    s.add_argument("--no-render", action="store_true", help="só resolve; não renderiza o vídeo")
    s.add_argument("--json", action="store_true", help="resultado em JSON na saída padrão (para agentes e scripts)")
    s.add_argument("--quiet", action="store_true", help="sem mensagens de progresso")
    _add_llm_flags(s)
    _add_render_flags(s)
    s.set_defaults(func=cmd_solve)

    d = sub.add_parser("demo", help="roda as demonstrações empacotadas (não precisa de LLM)")
    d.add_argument("--only", choices=list_demos(), help="roda só uma demonstração")
    d.add_argument("--json", action="store_true")
    d.add_argument("--quiet", action="store_true")
    d.add_argument("--no-render", action="store_true", help="só roda as etapas, sem gerar o vídeo")
    _add_render_flags(d)
    d.set_defaults(func=cmd_demo, attempts=3, allow_unverified=False)

    r = sub.add_parser("render", help="renderiza um animation-spec.json")
    r.add_argument("spec")
    _add_render_flags(r)
    r.set_defaults(func=cmd_render)

    v = sub.add_parser("validate", help="valida um artefato JSON")
    v.add_argument("kind", choices=sorted(VALIDATE_KINDS))
    v.add_argument("file")
    v.set_defaults(func=cmd_validate)

    sub.add_parser("list-demos", help="lista as demonstrações").set_defaults(func=cmd_list_demos)

    doc = sub.add_parser("doctor", help="verifica o ambiente (Manim, ffmpeg, LaTeX, modelo)")
    _add_llm_flags(doc)
    doc.set_defaults(func=cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except LLMError as exc:
        _err(f"✗ Modelo de linguagem: {exc}")
        _err("  Dica: rode 'hme doctor'. As demonstrações (hme demo) não precisam de modelo.")
        return EXIT_LLM
    except RenderError as exc:
        _err(f"✗ Renderização: {exc}")
        return EXIT_RENDER
    except (StageError, SpecError) as exc:
        _err(f"✗ {exc}")
        for detail in getattr(exc, "errors", [])[:8]:
            _err(f"   - {detail}")
        return EXIT_BLOCKED if isinstance(exc, StageError) else EXIT_USAGE
    except HermesEducationError as exc:
        _err(f"✗ {exc}")
        return EXIT_USAGE
    except KeyboardInterrupt:
        _err("Interrompido.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
