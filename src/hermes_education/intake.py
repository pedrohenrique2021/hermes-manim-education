"""Normalização da questão (componente "Question Input" da arquitetura).

Tudo aqui é determinístico: não há LLM. A saída segue ``question-input.schema.json``.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

from .errors import StageError
from .safe_math import latex_to_unicode
from .schemas import validate

SUBJECT_ALIASES = {
    "mathematics": "mathematics", "math": "mathematics", "matematica": "mathematics",
    "matemática": "mathematics", "mat": "mathematics",
    "physics": "physics", "fisica": "physics", "física": "physics", "fis": "physics",
}
MIN_CHOICES = 4


def slugify(text: str, max_length: int = 64) -> str:
    base = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    return base[:max_length].strip("-")


def make_question_id(statement: str, provided: str | None = None) -> str:
    if provided:
        slug = slugify(provided)
        if slug:
            return slug
    digest = hashlib.sha1(statement.encode("utf-8")).hexdigest()[:8]
    return f"q-{digest}"


# ---------------------------------------------------------------------------
# LaTeX simples -> texto
# ---------------------------------------------------------------------------
_CHOICE_COMMANDS = re.compile(r"\\(item|choice|CorrectChoice)\b")


def _extract_latex_choices(text: str) -> tuple[str, list[str], str | None] | None:
    """Detecta alternativas em ``\\item``/``\\choice`` e devolve (enunciado, alternativas, gabarito)."""
    matches = list(_CHOICE_COMMANDS.finditer(text))
    if len(matches) < MIN_CHOICES:
        return None
    stem = text[: matches[0].start()]
    stem = re.sub(r"\\begin\{(?:enumerate|itemize|choices|oneparchoices|checkboxes)\}(?:\[[^\]]*\])?", "", stem)
    choices: list[str] = []
    correct: str | None = None
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():end]
        body = re.sub(r"\\end\{[a-z]+\}.*", "", body, flags=re.S)
        choices.append(body.strip())
        if match.group(1) == "CorrectChoice":
            correct = chr(ord("A") + index)
    return stem, choices, correct


def to_plain_text(text: str) -> str:
    """Converte LaTeX simples (``$x^2$``, ``\\textbf{}``, ``\\%``) em texto legível."""
    s = text.replace("\r\n", "\n").replace("\u00a0", " ")

    def math(match: re.Match[str]) -> str:
        inner = match.group(1) or match.group(2) or match.group(3)
        return latex_to_unicode(inner)

    # `$...$` só é matemática quando o `$` não faz parte de uma moeda (R$, US$) nem está escapado.
    s = re.sub(
        r"(?<![A-Za-z\\])\$\$(.+?)\$\$|\\\((.+?)\\\)|(?<![A-Za-z\\$])\$(?![\s$])(.+?)(?<![\s\\])\$(?!\$)",
        math, s, flags=re.S,
    )
    for _ in range(3):
        s = re.sub(r"\\(?:textbf|textit|emph|text|underline|mathrm)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\begin\{[^}]*\}(?:\[[^\]]*\])?|\\end\{[^}]*\}", " ", s)
    s = s.replace("\\%", "%").replace("\\&", "&").replace("\\$", "$").replace("~", " ")
    s = re.sub(r"\\\\\s*", "\n", s)
    s = re.sub(r"\\(?:newline|par|noindent|medskip|bigskip|smallskip)\b", "\n", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n[ \t]+", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


# ---------------------------------------------------------------------------
# Alternativas em texto simples
# ---------------------------------------------------------------------------
_PAREN_MARKER = re.compile(r"(?<![\w)])\(?([A-Ea-e])\)[ \t]*")
_DOT_MARKER = re.compile(r"(?m)^[ \t]*([A-Ea-e])[.\-–—][ \t]+")


def _find_plain_choices(text: str) -> tuple[str, list[tuple[str, str]]] | None:
    markers = [(m.start(), m.end(), m.group(1).upper()) for m in _PAREN_MARKER.finditer(text)]
    markers += [(m.start(), m.end(), m.group(1).upper()) for m in _DOT_MARKER.finditer(text)]
    markers.sort()
    best: list[tuple[int, int, str]] = []
    for start_index, marker in enumerate(markers):
        if marker[2] != "A":
            continue
        sequence = [marker]
        expected = "B"
        for nxt in markers[start_index + 1:]:
            if nxt[2] == expected and nxt[0] >= sequence[-1][1]:
                sequence.append(nxt)
                expected = chr(ord(expected) + 1)
                if expected > "E":
                    break
        if len(sequence) >= MIN_CHOICES:
            best = sequence  # fica com a última sequência válida (alternativas ficam no fim)
    if not best:
        return None
    stem = text[: best[0][0]].strip()
    choices: list[tuple[str, str]] = []
    for index, (_start, end, label) in enumerate(best):
        stop = best[index + 1][0] if index + 1 < len(best) else len(text)
        choices.append((label, text[end:stop].strip()))
    return stem, choices


# ---------------------------------------------------------------------------
# API principal
# ---------------------------------------------------------------------------
def normalize_subject(subject: str | None) -> str | None:
    if subject is None:
        return None
    key = subject.strip().lower()
    if key not in SUBJECT_ALIASES:
        raise StageError("intake", f"Matéria desconhecida: {subject!r}. Use mathematics ou physics.")
    return SUBJECT_ALIASES[key]


def normalize_official_answer(answer: str | None, labels: list[str]) -> str | None:
    if answer is None:
        return None
    cleaned = answer.strip()
    if not cleaned:
        return None
    match = re.fullmatch(r"(?:alternativa|letra|gabarito)?\s*[:\-]?\s*\(?([A-Ea-e])\)?\.?", cleaned, flags=re.I)
    if match and (not labels or match.group(1).upper() in labels):
        return match.group(1).upper()
    return cleaned


def normalize_question(
    statement: str,
    *,
    question_id: str | None = None,
    subject: str | None = None,
    official_answer: str | None = None,
    source: dict[str, Any] | None = None,
    parse_choices: bool = True,
) -> dict[str, Any]:
    """Devolve um ``QuestionInput`` validado."""
    if not statement or not statement.strip():
        raise StageError("intake", "O enunciado está vazio.")
    raw = statement.strip()

    stem = raw
    choices: list[tuple[str, str]] = []
    latex_official: str | None = None

    if parse_choices:
        latex = _extract_latex_choices(raw)
        if latex is not None:
            stem, items, latex_official = latex
            choices = [(chr(ord("A") + i), to_plain_text(item)) for i, item in enumerate(items)]
            stem = to_plain_text(stem)
        else:
            plain_raw = to_plain_text(raw)
            found = _find_plain_choices(plain_raw)
            if found is not None:
                stem, choices = found
            else:
                stem = plain_raw
    else:
        stem = to_plain_text(raw)

    stem = stem.strip()
    if not stem:
        raise StageError("intake", "Não encontrei o texto do enunciado (só alternativas?).")

    labels = [label for label, _ in choices]
    answer = normalize_official_answer(official_answer, labels) or latex_official

    artifact: dict[str, Any] = {
        "schema_version": "1.1",
        "question_id": make_question_id(raw, question_id),
        "statement": stem,
        "raw_statement": raw if raw != stem else None,
        "choices": [{"label": label, "text": text} for label, text in choices if text],
        "official_answer": answer,
        "subject_hint": normalize_subject(subject),
        "source": source,
    }
    errors = validate("question-input", artifact)
    if errors:
        raise StageError("intake", "A questão normalizada é inválida.", errors)
    return artifact
