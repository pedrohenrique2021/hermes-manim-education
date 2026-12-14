"""Prompts das etapas com LLM. Tudo em português, curto e com um exemplo (few-shot)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DEMO_DIR = Path(__file__).resolve().parents[1] / "data" / "demo"
EXAMPLE = "area-hectare"

# campos do QuestionAnalysis preenchidos pelo código (o modelo não os produz)
ANALYSIS_CODE_FIELDS = ("schema_version", "question_id", "source", "statement", "choices", "official_answer")
# campos do SolutionDraft preenchidos pelo código
SOLUTION_CODE_FIELDS = ("schema_version", "question_id")

SYSTEM_ANALYSIS = """Você é um analista de questões de vestibular de Matemática e Física.
Leia a questão e responda com UM único objeto JSON (sem texto antes ou depois, sem Markdown).
NÃO resolva a questão: só organize o que ela informa e pede.

Regras:
- Escreva em português.
- given_data: cada dado explícito, com name, value, unit (ou null) e source_evidence (trecho copiado do enunciado).
- unknowns: o que se quer descobrir.
- Nunca invente dados. Se faltar informação essencial ou houver duas leituras possíveis, descreva em ambiguities e use status "needs_review".
- Use status "ready_for_solution" apenas quando houver informação suficiente e nenhuma ambiguidade relevante.
- subject: "mathematics" ou "physics". question_type: "multiple_choice" se houver alternativas, senão "open_ended".
- confidence: número de 0 a 1.
- visual_inputs: [] (não há figuras nesta versão)."""

SYSTEM_SOLUTION = """Você é um professor que resolve questões de vestibular de Matemática e Física em passos curtos,
pensando em explicar visualmente em um vídeo. Responda com UM único objeto JSON (sem Markdown nem texto extra).

Regras de conteúdo:
- De 3 a 6 passos; cada passo muda UMA coisa. goal (até 90 caracteres) diz o que o passo faz; reasoning (até 220) diz POR QUÊ.
- expression_before / expression_after: SOMENTE expressões matemáticas em sintaxe Python/SymPy:
  potência com **, multiplicação sempre com *, divisão com /, sqrt(), pi, sin(30°) (graus são aceitos),
  decimais com ponto (0.5). Nada de texto, unidades ou letras de alternativa nessas expressões.
  Se o passo não tem conta, use null. A expressão "depois" deve ser matematicamente igual à "antes".
- formula_or_law: a fórmula ou lei usada (texto livre, ex.: "s = v₀·t + a·t²/2"), ou null.
- check_expression: UMA expressão (mesma sintaxe) que, calculada a partir dos DADOS da questão, dá o valor da resposta final.
  Escreva a conta completa (ex.: 5*100**2), não copie só o número final.
- computed_answer: value (valor final, sem a unidade), unit (ou null) e choice (a LETRA da alternativa que corresponde ao seu resultado; null se não houver alternativas).
- key_points: de 1 a 3 ideias que o aluno precisa entender (ids K1, K2, ...). Em cada passo, key_point_ids referencia esses ids.
- common_error: o erro mais comum e a letra da alternativa errada a que ele leva (ou null).
- O gabarito oficial NÃO é fornecido: resolva de verdade.
- visual (opcional, em no máximo 2 passos; omita se não ajudar). kind e params:
  * function_graph: {"expression": "x**2-6*x+8", "x_range": [-1, 7], "y_range": [-3, 12], "x_label": "t (s)", "y_label": "s (m)", "points": [{"x": 3, "y": -1, "label": "vértice"}]}
    (a variável é sempre x; y_range, rótulos e points são opcionais)
  * unit_square_grid: {"n": 10, "outer_label": "100 m", "cell_label": "cada quadradinho = 100 m²", "total_label": "1 hm² = 10 000 m²"}
  * number_line: {"range": [0, 10, 1], "marks": [{"value": 3, "label": "A"}]}
  * bar_chart: {"labels": ["Original", "Desconto"], "values": [1250, 250], "highlight_index": 1, "unit": "R$"}
  * inclined_plane: {"angle_deg": 30, "forces": ["peso", "normal", "atrito", "componentes"]}"""


@lru_cache(maxsize=1)
def _example() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    base = DEMO_DIR / EXAMPLE
    load = lambda name: json.loads((base / name).read_text(encoding="utf-8"))  # noqa: E731
    return load("question.json"), load("analysis.json"), load("solution.json")


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1)


def question_view(question: dict[str, Any]) -> dict[str, Any]:
    """O que o modelo vê da questão (nunca o gabarito oficial)."""
    return {
        "enunciado": question["statement"],
        "alternativas": [f"{c['label']}) {c['text']}" for c in question["choices"]],
    }


def analysis_messages(question: dict[str, Any]) -> list[dict[str, str]]:
    ex_q, ex_analysis, _ = _example()
    example_question = {"enunciado": ex_q["statement"].split(" A) ")[0],
                        "alternativas": ["A) 500", "B) 5 000", "C) 50 000", "D) 500 000", "E) 5 000 000"]}
    user = (
        "EXEMPLO\nQuestão:\n" + _dump(example_question) + "\nResposta:\n" + _dump(ex_analysis)
        + "\n\nAGORA É A SUA VEZ\nQuestão:\n" + _dump(question_view(question))
        + "\nResponda apenas com o JSON da análise."
    )
    return [{"role": "system", "content": SYSTEM_ANALYSIS}, {"role": "user", "content": user}]


def solution_messages(question: dict[str, Any], analysis: dict[str, Any]) -> list[dict[str, str]]:
    ex_q, ex_analysis, ex_solution = _example()
    example_question = {"enunciado": ex_q["statement"].split(" A) ")[0],
                        "alternativas": ["A) 500", "B) 5 000", "C) 50 000", "D) 500 000", "E) 5 000 000"]}
    brief = {k: analysis[k] for k in ("objective", "given_data", "unknowns", "constraints_and_assumptions", "key_concepts")}
    ex_brief = {k: ex_analysis[k] for k in brief}
    user = (
        "EXEMPLO\nQuestão:\n" + _dump(example_question) + "\nAnálise:\n" + _dump(ex_brief)
        + "\nResolução:\n" + _dump(ex_solution)
        + "\n\nAGORA É A SUA VEZ\nQuestão:\n" + _dump(question_view(question))
        + "\nAnálise:\n" + _dump(brief) + "\nResponda apenas com o JSON da resolução."
    )
    return [{"role": "system", "content": SYSTEM_SOLUTION}, {"role": "user", "content": user}]


def repair_message(errors: list[str]) -> dict[str, str]:
    listing = "\n".join(f"- {e}" for e in errors[:12])
    return {
        "role": "user",
        "content": "Sua resposta tem problemas:\n" + listing
        + "\n\nCorrija e responda de novo com UM objeto JSON completo (todos os campos), sem texto extra.",
    }
