import pytest

from hermes_education.errors import StageError
from hermes_education.intake import make_question_id, normalize_question, slugify, to_plain_text
from hermes_education.schemas import validate

PISCINA = ("A maior piscina do mundo cobre 8 hectares. Sabe-se que 1 hectare corresponde a 1 hectômetro quadrado. "
           "Qual é a área em metros quadrados? A) 8 B) 80 C) 800 D) 8 000 E) 80 000")


def test_inline_choices_and_official_answer():
    q = normalize_question(PISCINA, question_id="Enem 2014 – Q07", subject="matematica", official_answer="e")
    assert [c["label"] for c in q["choices"]] == list("ABCDE")
    assert q["choices"][3]["text"] == "8 000"
    assert q["statement"].endswith("metros quadrados?")
    assert q["official_answer"] == "E" and q["subject_hint"] == "mathematics"
    assert q["question_id"] == "enem-2014-q07"
    assert validate("question-input", q) == []


@pytest.mark.parametrize("text", [
    "Quanto é 2+2?\n(A) 3\n(B) 4\n(C) 5\n(D) 6",
    "Quanto é 2+2?\nA. 3\nB. 4\nC. 5\nD. 6",
    "Quanto é 2+2? a) 3 b) 4 c) 5 d) 6",
])
def test_other_choice_formats(text):
    q = normalize_question(text)
    assert [c["text"] for c in q["choices"]] == ["3", "4", "5", "6"] and q["statement"] == "Quanto é 2+2?"


def test_sub_items_are_not_choices():
    q = normalize_question("Seja f(x)=x^2. a) calcule f(2) b) calcule f(3)")
    assert q["choices"] == []


def test_latex_environment_choices_and_correct_choice():
    tex = r"""Calcule $\sqrt{16}+2^3$.
\begin{choices}
\choice 10
\choice 11
\CorrectChoice 12
\choice 14
\end{choices}"""
    q = normalize_question(tex)
    assert len(q["choices"]) == 4 and q["official_answer"] == "C"
    assert "√" in q["statement"]
    assert q["raw_statement"] == tex.strip()
    enum = r"Valor de $x^{2}$: \begin{enumerate}\item $1$ \item $2$ \item $3$ \item $4$ \end{enumerate}"
    assert [c["text"] for c in normalize_question(enum)["choices"]] == ["1", "2", "3", "4"]


def test_currency_is_not_latex_math():
    q = normalize_question("Custa R$ 1.250,00 com 20% off. Qual o preço? A) R$ 250,00 B) R$ 1.000,00 C) R$ 1.050,00 D) R$ 1.230,00")
    assert len(q["choices"]) == 4 and "R$ 1.250,00" in q["statement"]
    assert "x²" in to_plain_text("área $x^{2}$ e R$ 5 e R$ 6")


def test_official_answer_as_value_and_errors():
    q = normalize_question("Resolva x^2-5x+6=0.", official_answer="2 e 3")
    assert q["official_answer"] == "2 e 3" and q["choices"] == []
    with pytest.raises(StageError):
        normalize_question("   ")
    with pytest.raises(StageError):
        normalize_question("Texto", subject="historia")
    with pytest.raises(StageError):
        normalize_question("A) 1 B) 2 C) 3 D) 4")  # só alternativas


def test_ids():
    assert slugify("Fuvest 2023 — Questão 12!") == "fuvest-2023-questao-12"
    assert make_question_id("abc").startswith("q-") and make_question_id("abc") == make_question_id("abc")
    assert make_question_id("abc", "x y") == "x-y"
