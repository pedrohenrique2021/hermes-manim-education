import pytest
import sympy

from hermes_education import safe_math as sm
from hermes_education.errors import SafeMathError


@pytest.mark.parametrize("expr,expected", [
    ("8*100**2", 80000), ("8 * 100^2", 80000), ("5*10000", 50000), ("3**2-6*3+8", -1),
    ("10*sin(30°)", 5), ("log10(1000)", 3), ("factorial(5)/factorial(3)", 20), ("comb(5,2)", 10),
    ("250*0.8", 200), ("1250*(1-20/100)", 1000), ("2x+3", None), ("3(4+1)", 15), ("20%*50", 10),
    ("√(16)+2²", 8), ("-(-6)/(2*1)", 3),
])
def test_evaluate(expr, expected):
    value = sm.evaluate(expr)
    if expected is not None:
        assert sympy.simplify(value - expected) == 0


@pytest.mark.parametrize("expr", [
    '__import__("os").system("ls")', "(1).__class__", 'open("x")', "9**9**9", "(lambda: 1)()", '"a"*3',
    "log(100)", "1/0", "a.b", "x[0]", "import os", "", "x" * 500, "sin(1, 2)", "os.system(1)", "[1,2]",
])
def test_evaluate_rejects_unsafe_or_invalid(expr):
    with pytest.raises(SafeMathError):
        sm.evaluate(expr)


@pytest.mark.parametrize("expr,latex", [
    ("-(-6)/(2*1)", r"\frac{-\left(-6\right)}{2 \cdot 1}"),
    ("3**2-6*3+8", r"3^{2} - 6 \cdot 3 + 8"),
    ("x**2-6*x+8", r"x^{2} - 6 x + 8"),
    ("5*10000", r"5 \cdot 10\,000"),
    ("10*sin(30°)", r"10 \sin\left(30^{\circ}\right)"),
    ("(x-2)*(x-3)=0", r"\left(x - 2\right) \cdot \left(x - 3\right) = 0"),
    ("2*x+3>=11", r"2 x + 3 \geq 11"),
    ("250*0.8", r"250 \cdot 0{,}8"),
    ("sqrt(2)/2", r"\frac{\sqrt{2}}{2}"),
    ("v0*t + a*t**2/2", r"v_{0} \cdot t + \frac{a \cdot t^{2}}{2}"),
    ("(a+b)**2", r"\left(a + b\right)^{2}"),
])
def test_to_latex_preserves_the_written_calculation(expr, latex):
    assert sm.to_latex(expr) == latex
    assert sm.validate_latex(latex) == []


def test_latex_validation_blocks_dangerous_commands():
    assert sm.validate_latex(r"\frac{a}{b}") == []
    for bad in [r"\input{/etc/passwd}", r"\write18{ls}", r"\def\x{1}", r"\usepackage{x}", r"\catcode`\~=0", "", r"\frac{a}{b"]:
        assert sm.validate_latex(bad), bad


@pytest.mark.parametrize("expr,text", [
    ("x**2-6*x+8", "x² - 6x + 8"), ("3*10**8", "3 · 10⁸"), ("sqrt(2)/2", "√2/2"), ("v0*t", "v₀ · t"),
    ("comb(5,2)", "C(5, 2)"),
])
def test_unicode_fallback(expr, text):
    assert sm.to_unicode(expr) == text


def test_to_callable_and_range():
    fn = sm.to_callable("x**2-6*x+8")
    assert fn(3) == -1
    low, high = sm.sample_range(fn, 0, 6)
    assert low == -1 and high == 8
    assert sm.to_callable("1/x")(0) != sm.to_callable("1/x")(0)  # nan
    with pytest.raises(SafeMathError):
        sm.to_callable("x*y")


@pytest.mark.parametrize("text,value", [
    ("80 000", 80000), ("8.000", 8000), ("1,5", 1.5), ("-3", -3), ("1.234.567", 1234567), ("0.5", 0.5),
    ("R$ 1.000,00", 1000), ("80 000 m²", 80000), ("5 m/s²", 5), ("−1", -1), ("3,0 × 10^8 m/s", 3e8),
])
def test_choice_values(text, value):
    candidates = sm.choice_values(text)
    assert candidates and any(abs(float(sm.to_float(c)) - value) < 1e-6 for c, _ in candidates)


def test_choice_values_special_cases():
    assert any(abs(sm.to_float(v) - 0.25) < 1e-9 for v, _ in sm.choice_values("25%"))
    assert sm.values_match(sm.evaluate("2*sqrt(3)"), sm.choice_values("2√3"))
    assert sm.values_match(sm.evaluate("sqrt(2)"), sm.choice_values("1,41"))
    assert not sm.values_match(sm.evaluate("sqrt(2)"), sm.choice_values("1,42"))
    assert not sm.values_match(sm.evaluate("80000"), sm.choice_values("8 000"))
    assert sm.choice_values("sem número aqui") == []


def test_number_formatting():
    assert sm.fmt_number(50000) == "50 000" and sm.fmt_number(1250) == "1250" and sm.fmt_number(0.5) == "0,5"
    assert sm.with_unit("5", "m/s²") == "5 m/s²" and sm.with_unit("250", "R$") == "R$ 250" and sm.with_unit("30", "°") == "30°"
