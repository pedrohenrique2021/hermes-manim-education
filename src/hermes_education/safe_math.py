"""Matemática segura para dados vindos de um modelo de linguagem.

Nada aqui usa ``eval``/``exec``. As expressões são analisadas com ``ast`` e só
os nós da allowlist abaixo são convertidos em objetos SymPy.

Três usos principais:

* ``evaluate`` — valor exato de uma expressão (verificação de respostas);
* ``to_latex`` — texto LaTeX *sem simplificar* (para mostrar a conta no vídeo);
* ``to_callable`` — função numérica de uma variável (para desenhar gráficos).
"""

from __future__ import annotations

import ast
import math
import re
from typing import Any, Callable

import sympy
from sympy import Integer, Rational, Symbol

from .errors import SafeMathError

MAX_LENGTH = 400
MAX_NODES = 300
MAX_EXPONENT = 1000

_SUPERSCRIPTS = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁻": "-",
}
_RELATIONS = [("<=", r"\leq"), (">=", r"\geq"), ("!=", r"\neq"), ("<", "<"), (">", ">"), ("=", "=")]

FUNCTIONS = {
    "sqrt", "cbrt", "root", "sin", "cos", "tan", "asin", "acos", "atan",
    "ln", "log10", "log2", "log", "exp", "abs", "factorial", "binomial", "comb", "deg",
}
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,2}$")


# ---------------------------------------------------------------------------
# Normalização textual
# ---------------------------------------------------------------------------
def normalize_math_text(text: str) -> str:
    """Converte notações comuns (unicode, ``^``, ``%``, ``2x``) para sintaxe Python."""
    if not isinstance(text, str):
        raise SafeMathError("A expressão precisa ser texto.")
    s = text.strip()
    if not s:
        raise SafeMathError("Expressão vazia.")
    if len(s) > MAX_LENGTH:
        raise SafeMathError(f"Expressão longa demais (máximo {MAX_LENGTH} caracteres).")

    s = (s.replace("−", "-").replace("–", "-").replace("×", "*").replace("·", "*")
         .replace("÷", "/").replace("≤", "<=").replace("≥", ">=").replace("≠", "!=")
         .replace("π", "pi").replace("\u00a0", " "))
    # expoentes em sobrescrito: x² -> x**2
    s = re.sub(r"([⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)", lambda m: "**" + "".join(_SUPERSCRIPTS[c] for c in m.group(1)), s)
    s = s.replace("^", "**")
    # raiz: √(…) e √3, √x
    s = re.sub(r"√\s*\(", "sqrt(", s)
    s = re.sub(r"√\s*([A-Za-z0-9_.]+)", r"sqrt(\1)", s)
    # graus: 30° -> (30*pi/180)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*°", r"deg(\1)", s)
    # porcentagem: 20% -> (20/100)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", s)
    # multiplicação implícita: 2x, 2(x+1), )(, 3sqrt(2)
    s = re.sub(r"(?<![A-Za-z_\d.])(\d+(?:\.\d+)?)\s*(?=[A-Za-z(])", r"\1*", s)
    s = re.sub(r"\)\s*(?=[A-Za-z(\d])", ")*", s)
    return s


def split_relation(text: str) -> tuple[str, str, str] | None:
    """Divide ``a = b`` / ``a <= b`` em (lado esquerdo, operador, lado direito)."""
    s = normalize_math_text(text)
    for op, _latex in _RELATIONS:
        if op == "=" and ("==" in s):
            s = s.replace("==", "=")
        # procura o operador fora de parênteses
        depth = 0
        i = 0
        while i < len(s):
            ch = s[i]
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth -= 1
            elif depth == 0 and s.startswith(op, i):
                if op in ("<", ">") and i + 1 < len(s) and s[i + 1] == "=":
                    i += 1
                    continue
                if op == "=" and i > 0 and s[i - 1] in "<>!":
                    i += 1
                    continue
                return s[:i].strip(), op, s[i + len(op):].strip()
            i += 1
    return None


# ---------------------------------------------------------------------------
# Construção SymPy a partir da AST
# ---------------------------------------------------------------------------
class _Builder:
    def __init__(self, evaluate: bool):
        self.evaluate = evaluate
        self.nodes = 0

    def build(self, node: ast.AST) -> Any:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise SafeMathError("Expressão complexa demais.")
        ev = self.evaluate

        if isinstance(node, ast.Expression):
            return self.build(node.body)
        if isinstance(node, ast.Constant):
            value = node.value
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SafeMathError(f"Constante não permitida: {value!r}")
            if isinstance(value, int):
                return Integer(value)
            if not self.evaluate:
                return sympy.Float(repr(value), 15)
            return Rational(repr(value))
        if isinstance(node, ast.Name):
            if node.id == "pi":
                return sympy.pi
            if node.id.startswith("__") or not _NAME_RE.match(node.id):
                raise SafeMathError(f"Nome não permitido: {node.id!r}")
            if node.id in FUNCTIONS:
                raise SafeMathError(f"{node.id!r} é uma função; use {node.id}(...).")
            return Symbol(node.id)
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.UAdd):
                return self.build(node.operand)
            if isinstance(node.op, ast.USub):
                if isinstance(node.operand, ast.Constant) and not isinstance(node.operand.value, bool):
                    return -self.build(node.operand)
                return sympy.Mul(Integer(-1), self.build(node.operand), evaluate=ev)
            raise SafeMathError("Operador unário não permitido.")
        if isinstance(node, ast.BinOp):
            left = self.build(node.left)
            right = self.build(node.right)
            if isinstance(node.op, ast.Add):
                return self._join(sympy.Add, left, right)
            if isinstance(node.op, ast.Sub):
                if isinstance(node.right, ast.Constant) and ev is False:
                    return sympy.Add(left, -right, evaluate=ev)
                return sympy.Add(left, sympy.Mul(Integer(-1), right, evaluate=ev), evaluate=ev)
            if isinstance(node.op, ast.Mult):
                return self._join(sympy.Mul, left, right)
            if isinstance(node.op, ast.Div):
                if ev and right == 0:
                    raise SafeMathError("Divisão por zero.")
                return sympy.Mul(left, sympy.Pow(right, Integer(-1), evaluate=ev), evaluate=ev)
            if isinstance(node.op, ast.Pow):
                if ev:
                    exp = right
                    if exp.is_number and abs(float(sympy.N(exp))) > MAX_EXPONENT:
                        raise SafeMathError("Expoente grande demais.")
                    if left.is_number and exp.is_number and abs(float(sympy.N(exp))) * math.log10(max(abs(float(sympy.N(left))), 1.0000001)) > 400:
                        raise SafeMathError("Resultado grande demais.")
                return sympy.Pow(left, right, evaluate=ev)
            raise SafeMathError("Operador binário não permitido.")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.keywords:
                raise SafeMathError("Chamada de função não permitida.")
            return self._call(node.func.id, [self.build(a) for a in node.args])
        if isinstance(node, ast.Tuple):
            return tuple(self.build(e) for e in node.elts)
        raise SafeMathError(f"Sintaxe não permitida: {type(node).__name__}")

    def _join(self, cls: Any, left: Any, right: Any) -> Any:
        if self.evaluate:
            return cls(left, right)
        args: list[Any] = []
        for item in (left, right):
            if isinstance(item, cls):
                args.extend(item.args)
            else:
                args.append(item)
        return cls(*args, evaluate=False)

    def _call(self, name: str, args: list[Any]) -> Any:
        ev = self.evaluate
        if name not in FUNCTIONS:
            raise SafeMathError(f"Função não permitida: {name!r}")

        def need(n: int) -> None:
            if len(args) != n:
                raise SafeMathError(f"{name}() espera {n} argumento(s).")

        if name == "deg":
            need(1)
            return sympy.Mul(args[0], sympy.pi / 180, evaluate=ev)
        if name == "sqrt":
            need(1)
            return sympy.Pow(args[0], Rational(1, 2), evaluate=ev)
        if name == "cbrt":
            need(1)
            return sympy.Pow(args[0], Rational(1, 3), evaluate=ev)
        if name == "root":
            need(2)
            if not (args[1].is_Integer and args[1] != 0):
                raise SafeMathError("root(x, n): n precisa ser inteiro não nulo.")
            return sympy.Pow(args[0], Rational(1, int(args[1])), evaluate=ev)
        if name in ("sin", "cos", "tan", "asin", "acos", "atan"):
            need(1)
            return getattr(sympy, name)(args[0], evaluate=ev)
        if name == "ln":
            need(1)
            return sympy.log(args[0], evaluate=ev)
        if name == "log10":
            need(1)
            return sympy.log(args[0], 10, evaluate=ev)
        if name == "log2":
            need(1)
            return sympy.log(args[0], 2, evaluate=ev)
        if name == "log":
            if len(args) != 2:
                raise SafeMathError("log(x, base) exige a base; use ln(x) ou log10(x).")
            return sympy.log(args[0], args[1], evaluate=ev)
        if name == "exp":
            need(1)
            return sympy.exp(args[0], evaluate=ev)
        if name == "abs":
            need(1)
            return sympy.Abs(args[0], evaluate=ev)
        if name == "factorial":
            need(1)
            if ev and args[0].is_number and float(sympy.N(args[0])) > 200:
                raise SafeMathError("Fatorial grande demais.")
            return sympy.factorial(args[0], evaluate=ev)
        # comb / binomial
        need(2)
        if ev and args[0].is_number and float(sympy.N(args[0])) > 1000:
            raise SafeMathError("Binomial grande demais.")
        return sympy.binomial(args[0], args[1], evaluate=ev)


def _parse(text: str, evaluate: bool) -> Any:
    s = normalize_math_text(text)
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError as exc:
        raise SafeMathError(f"Expressão inválida: {text!r} ({exc.msg})") from exc
    try:
        return _Builder(evaluate).build(tree)
    except SafeMathError:
        raise
    except (TypeError, ValueError, ZeroDivisionError, RecursionError, OverflowError) as exc:
        raise SafeMathError(f"Não foi possível interpretar {text!r}: {exc}") from exc


def evaluate(text: str) -> Any:
    """Valor exato (SymPy) de uma expressão. Aceita tupla ``(a, b)``."""
    value = _parse(text, evaluate=True)
    return value


def display_expr(text: str) -> Any:
    """Expressão SymPy sem simplificação (preserva a conta como escrita)."""
    return _parse(text, evaluate=False)


def free_symbols(text: str) -> set[str]:
    value = _parse(text, evaluate=True)
    items = value if isinstance(value, tuple) else (value,)
    names: set[str] = set()
    for item in items:
        names |= {str(s) for s in item.free_symbols}
    return names


def to_float(value: Any) -> float:
    return float(sympy.N(value))


def is_numeric(value: Any) -> bool:
    return not isinstance(value, tuple) and getattr(value, "is_number", False) and value.is_real is not False


# ---------------------------------------------------------------------------
# LaTeX e unicode
# ---------------------------------------------------------------------------
_LATEX_ALLOWED_COMMANDS = {
    "frac", "dfrac", "sqrt", "cdot", "times", "div", "pm", "mp", "leq", "geq", "neq", "approx",
    "text", "mathrm", "mathbf", "left", "right", "sin", "cos", "tan", "arcsin", "arccos", "arctan",
    "log", "ln", "exp", "pi", "theta", "alpha", "beta", "gamma", "delta", "Delta", "omega", "Omega",
    "lambda", "mu", "sigma", "rho", "tau", "phi", "varphi", "epsilon", "varepsilon", "sum", "int",
    "infty", "rightarrow", "Rightarrow", "leftrightarrow", "Leftrightarrow", "to", "quad", "qquad",
    "vec", "hat", "bar", "overline", "underline", "circ", "binom", "ldots", "cdots", "implies",
    "therefore", "because", "angle", "perp", "parallel", "in", "notin", "cup", "cap", "subset",
    "subseteq", "setminus", "partial", "nabla", "lim", "max", "min", "mid", "ne", "le", "ge",
    "neg", "land", "lor", "forall", "exists", "emptyset", "mathbb", "operatorname", "bigl", "bigr",
    "displaystyle", "textstyle", "tfrac", "cancel", "underbrace", "overbrace", "boxed", "mathit",
}
_LATEX_ALLOWED_ESCAPES = set(",;:!{}%&_# \\|")


def validate_latex(latex: str) -> list[str]:
    """Allowlist de comandos LaTeX (evita ``\\input``, ``\\write18`` etc.)."""
    errors: list[str] = []
    if not isinstance(latex, str) or not latex.strip():
        return ["LaTeX vazio."]
    if len(latex) > 300:
        errors.append("LaTeX longo demais (máximo 300 caracteres).")
    for match in re.finditer(r"\\([A-Za-z]+|.)", latex):
        token = match.group(1)
        if token.isalpha():
            if token not in _LATEX_ALLOWED_COMMANDS:
                errors.append(f"Comando LaTeX não permitido: \\{token}")
        elif token not in _LATEX_ALLOWED_ESCAPES:
            errors.append(f"Escape LaTeX não permitido: \\{token}")
    if latex.count("{") != latex.count("}"):
        errors.append("Chaves desbalanceadas no LaTeX.")
    return errors


def _group_thousands(latex: str) -> str:
    def repl(match: re.Match[str]) -> str:
        digits = match.group(0)
        out = []
        while len(digits) > 3:
            out.insert(0, digits[-3:])
            digits = digits[:-3]
        out.insert(0, digits)
        return r"\,".join(out)

    return re.sub(r"(?<![\d.,{\\])\d{5,}(?![\d.,}])", repl, latex)


def _expr_latex(expr: Any) -> str:
    if isinstance(expr, tuple):
        return ",\\ ".join(_expr_latex(e) for e in expr)
    text = sympy.latex(expr, decimal_separator="comma", order="none")
    return _group_thousands(text)



# ---------------------------------------------------------------------------
# Impressor LaTeX próprio (a conta aparece exatamente como foi escrita)
# ---------------------------------------------------------------------------
_GREEK = {"theta", "alpha", "beta", "gamma", "delta", "omega", "lambda", "mu", "sigma", "rho", "tau", "phi", "epsilon"}
_FUNC_LATEX = {"sin": r"\sin", "cos": r"\cos", "tan": r"\tan", "asin": r"\arcsin", "acos": r"\arccos",
               "atan": r"\arctan", "ln": r"\ln", "exp": r"\exp"}


def _name_latex(name: str) -> str:
    if name == "pi":
        return r"\pi"
    if name in _GREEK:
        return "\\" + name
    m = re.match(r"^([A-Za-z])_([A-Za-z0-9]+)$", name) or re.match(r"^([A-Za-z])(\d+)$", name)
    if m:
        return f"{m.group(1)}_{{{m.group(2)}}}"
    return name if len(name) == 1 else r"\mathrm{" + name + "}"


def _number_latex(value: int | float) -> str:
    if isinstance(value, int):
        return _group_thousands(str(value))
    text = repr(value)
    if "e" in text.lower():
        text = f"{value:f}".rstrip("0").rstrip(".")
    return _group_thousands(text.replace(".", "{,}"))


class _LatexPrinter:
    """Imprime a AST preservando a estrutura. Precedência: soma 1, produto 2, unário 3, potência 4, átomo 5."""

    def prec(self, node: ast.AST) -> int:
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, (ast.Add, ast.Sub)):
                return 1
            if isinstance(node.op, ast.Mult):
                return 2
            if isinstance(node.op, ast.Div):
                return 5  # vira \frac
            return 4
        if isinstance(node, ast.UnaryOp):
            return 3
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and node.value < 0:
            return 3
        return 5

    def wrap(self, node: ast.AST, minimum: int) -> str:
        text = self.p(node)
        return rf"\left({text}\right)" if self.prec(node) < minimum else text

    def p(self, node: ast.AST) -> str:  # noqa: C901 - um despacho por tipo de nó
        if isinstance(node, ast.Expression):
            return self.p(node.body)
        if isinstance(node, ast.Constant):
            return _number_latex(node.value)
        if isinstance(node, ast.Name):
            return _name_latex(node.id)
        if isinstance(node, ast.Tuple):
            return r",\ ".join(self.p(e) for e in node.elts)
        if isinstance(node, ast.UnaryOp):
            sign = "-" if isinstance(node.op, ast.USub) else ""
            return sign + self.wrap(node.operand, 4 if sign else 3)
        if isinstance(node, ast.BinOp):
            op = node.op
            if isinstance(op, ast.Add):
                return f"{self.wrap(node.left, 1)} + {self.wrap(node.right, 1)}"
            if isinstance(op, ast.Sub):
                return f"{self.wrap(node.left, 1)} - {self.wrap(node.right, 2)}"
            if isinstance(op, ast.Div):
                return rf"\frac{{{self.p(node.left)}}}{{{self.p(node.right)}}}"
            if isinstance(op, ast.Pow):
                base = self.wrap(node.left, 5)
                return f"{base}^{{{self.p(node.right)}}}"
            if isinstance(op, ast.Mult):
                return self.product(node)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return self.call(node.func.id, node.args)
        raise SafeMathError("Não consegui escrever a expressão em LaTeX.")

    def factors(self, node: ast.AST) -> list[ast.AST]:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            return self.factors(node.left) + self.factors(node.right)
        return [node]

    def starts_with_digit(self, node: ast.AST) -> bool:
        while isinstance(node, (ast.BinOp, ast.UnaryOp)):
            if isinstance(node, ast.UnaryOp):
                return False
            if isinstance(node.op, ast.Div):
                return False
            node = node.left
        return isinstance(node, ast.Constant)

    def product(self, node: ast.AST) -> str:
        parts = self.factors(node)
        out = self.wrap(parts[0], 2)
        for previous, current in zip(parts, parts[1:]):
            text = self.wrap(current, 3 if isinstance(current, ast.UnaryOp) else 2)
            juxtapose = (isinstance(previous, ast.Constant) and not isinstance(previous.value, bool)
                         and not self.starts_with_digit(current)
                         and not (isinstance(current, ast.BinOp) and isinstance(current.op, ast.Div)))
            out += (" " if juxtapose else r" \cdot ") + text
        return out

    def call(self, name: str, args: list[ast.AST]) -> str:
        if name == "deg":
            return f"{self.p(args[0])}^{{\\circ}}"
        if name == "sqrt":
            return rf"\sqrt{{{self.p(args[0])}}}"
        if name == "cbrt":
            return rf"\sqrt[3]{{{self.p(args[0])}}}"
        if name == "root":
            return rf"\sqrt[{self.p(args[1])}]{{{self.p(args[0])}}}"
        if name in _FUNC_LATEX:
            return rf"{_FUNC_LATEX[name]}\left({self.p(args[0])}\right)"
        if name == "log10":
            return rf"\log_{{10}}\left({self.p(args[0])}\right)"
        if name == "log2":
            return rf"\log_{{2}}\left({self.p(args[0])}\right)"
        if name == "log":
            return rf"\log_{{{self.p(args[1])}}}\left({self.p(args[0])}\right)"
        if name == "abs":
            return rf"\left|{self.p(args[0])}\right|"
        if name == "factorial":
            return f"{self.wrap(args[0], 5)}!"
        return rf"\binom{{{self.p(args[0])}}}{{{self.p(args[1])}}}"  # comb/binomial


def _side_latex(text: str) -> str:
    s = normalize_math_text(text)
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError as exc:
        raise SafeMathError(f"Expressão inválida: {text!r} ({exc.msg})") from exc
    _Builder(True).build(tree)  # garante que só há nós permitidos (levanta SafeMathError)
    return _LatexPrinter().p(tree)


def to_latex(text: str) -> str:
    """LaTeX de uma expressão/equação/inequação, sem simplificar a conta."""
    relation = split_relation(text)
    if relation is None:
        return _side_latex(text)
    lhs, op, rhs = relation
    return f"{_side_latex(lhs)} {dict(_RELATIONS)[op]} {_side_latex(rhs)}"


_SUP = {"0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹", "-": "⁻", "+": "⁺"}
_SUB = {"0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄", "5": "₅", "6": "₆", "7": "₇", "8": "₈", "9": "₉"}
_SYMBOLS = [
    (r"\^\{?\\circ\}?", "°"), (r"\\left", ""), (r"\\right", ""), (r"\\,", " "), (r"\\;", " "), (r"\\!", ""),
    (r"\\ ", " "), (r"\\cdot", "·"), (r"\\times", "×"), (r"\\div", "÷"), (r"\\pm", "±"), (r"\\leq|\\le\b", "≤"),
    (r"\\geq|\\ge\b", "≥"), (r"\\neq|\\ne\b", "≠"), (r"\\approx", "≈"), (r"\\pi", "π"), (r"\\theta", "θ"),
    (r"\\alpha", "α"), (r"\\beta", "β"), (r"\\gamma", "γ"), (r"\\Delta", "Δ"), (r"\\delta", "δ"), (r"\\omega", "ω"),
    (r"\\lambda", "λ"), (r"\\mu", "μ"), (r"\\sigma", "σ"), (r"\\infty", "∞"), (r"\\rightarrow|\\to\b", "→"),
    (r"\\Rightarrow|\\implies", "⇒"), (r"\\quad|\\qquad", "  "),
]
_SIMPLE = re.compile(r"^[\w.,°π·√]+$")


def _paren(text: str) -> str:
    return text if _SIMPLE.match(text) else f"({text})"


def latex_to_unicode(latex: str) -> str:
    """Conversão de LaTeX simples para texto unicode (usada quando não há LaTeX instalado)."""
    s = latex
    for pattern, repl in _SYMBOLS:
        s = re.sub(pattern, repl, s)

    def sup(m: re.Match[str]) -> str:
        body = m.group(1) if m.group(1) is not None else m.group(2)
        return "".join(_SUP[c] for c in body) if all(c in _SUP for c in body) else "^" + _paren(body)

    def sub(m: re.Match[str]) -> str:
        body = m.group(1) if m.group(1) is not None else m.group(2)
        return "".join(_SUB[c] for c in body) if all(c in _SUB for c in body) else "_" + body

    for _ in range(10):  # de dentro para fora: só casa chaves sem chaves dentro
        before = s
        s = re.sub(r"\^\{([^{}]*)\}|\^([0-9A-Za-z+-])", sup, s)
        s = re.sub(r"_\{([^{}]*)\}|_([0-9])", sub, s)
        s = re.sub(r"\\sqrt\[([^{}]*)\]\{([^{}]*)\}", lambda m: f"{m.group(1)}√{_paren(m.group(2))}", s)
        s = re.sub(r"\\sqrt\{([^{}]*)\}", lambda m: "√" + _paren(m.group(1)), s)
        s = re.sub(r"\\(?:text|mathrm|mathbf|operatorname)\{([^{}]*)\}", r"\1", s)
        s = re.sub(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}", lambda m: f"{_paren(m.group(1))}/{_paren(m.group(2))}", s)
        s = re.sub(r"\\binom\{([^{}]*)\}\{([^{}]*)\}", r"C(\1, \2)", s)
        if s == before:
            break
    s = s.replace("{,}", ",").replace("{", "").replace("}", "")
    s = re.sub(r"\\([A-Za-z]+)", r"\1", s)
    s = re.sub(r"(\d) (?=(?:[A-Za-zα-ωΑ-Ω](?![A-Za-z])|[√(]))", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def to_unicode(text: str) -> str:
    """Texto unicode legível de uma expressão matemática."""
    return latex_to_unicode(to_latex(text))


# ---------------------------------------------------------------------------
# Gráficos
# ---------------------------------------------------------------------------
def to_callable(text: str, variable: str = "x") -> Callable[[float], float]:
    """Função ``float -> float`` de uma expressão em ``variable``."""
    value = _parse(text, evaluate=True)
    if isinstance(value, tuple):
        raise SafeMathError("Uma função de gráfico não pode ser uma tupla.")
    names = {str(s) for s in value.free_symbols}
    if names - {variable}:
        raise SafeMathError(f"A função só pode usar a variável {variable!r}; achei {sorted(names - {variable})}.")
    fn = sympy.lambdify(Symbol(variable), value, modules=["math"])

    def call(x: float) -> float:
        try:
            result = fn(x)
            result = float(result)
            return result if math.isfinite(result) else float("nan")
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            return float("nan")

    return call


def sample_range(fn: Callable[[float], float], x_min: float, x_max: float, n: int = 200) -> tuple[float, float]:
    """Intervalo (mín, máx) de ``fn`` em ``[x_min, x_max]`` ignorando valores indefinidos."""
    ys = []
    for i in range(n + 1):
        y = fn(x_min + (x_max - x_min) * i / n)
        if math.isfinite(y):
            ys.append(y)
    if not ys:
        raise SafeMathError("A função não está definida em nenhum ponto do intervalo.")
    return min(ys), max(ys)


# ---------------------------------------------------------------------------
# Números no formato brasileiro e alternativas
# ---------------------------------------------------------------------------
_THOUSANDS_DOT = re.compile(r"^[-+]?[1-9]\d{0,2}(\.\d{3})+(,\d+)?$")
_THOUSANDS_SPACE = re.compile(r"^[-+]?\d{1,3}( \d{3})+(,\d+)?$")
_PLAIN = re.compile(r"^[-+]?\d+([.,]\d+)?$")


def parse_number_br(text: str) -> Rational | None:
    """Interpreta números como ``80 000``, ``8.000``, ``1,5``, ``-3``. Devolve ``None`` se não for número."""
    s = text.strip().replace("\u00a0", " ").replace("−", "-")
    if _THOUSANDS_SPACE.match(s):
        s = s.replace(" ", "").replace(",", ".")
    elif _THOUSANDS_DOT.match(s):
        s = s.replace(".", "").replace(",", ".")
    elif _PLAIN.match(s):
        s = s.replace(",", ".")
    else:
        return None
    return Rational(s)


def _decimals_in(text: str) -> int:
    match = re.search(r"[.,](\d+)\s*$", text.strip())
    if match and not _THOUSANDS_DOT.match(text.strip()):
        return len(match.group(1))
    return 0


_LEADING_NUMBER = re.compile(r"^\s*(?:R\$\s*)?([-+−]?\d[\d .,\u00a0]*\d|[-+−]?\d)")
_SCI = re.compile(r"^\s*([-+−]?\d[\d.,]*)\s*[x×*·]\s*10\s*(?:\^|\*\*)?\s*\{?\s*([-−]?\d+)\s*\}?")


def choice_values(text: str) -> list[tuple[Any, int]]:
    """Possíveis valores numéricos de uma alternativa, com o nº de casas decimais escritas.

    Exemplos: ``"80 000"`` → 80000; ``"25%"`` → 25 e 1/4; ``"2√3"`` → 2·√3;
    ``"3,0 × 10^8 m/s"`` → 300000000.
    """
    raw = text.strip()
    results: list[tuple[Any, int]] = []

    num = parse_number_br(raw)
    if num is not None:
        return [(num, _decimals_in(raw))]

    sci = _SCI.match(raw)
    if sci:
        base = parse_number_br(sci.group(1))
        if base is not None:
            results.append((base * Integer(10) ** int(sci.group(2).replace("−", "-")), _decimals_in(sci.group(1))))
            return results

    pct = re.match(r"^\s*([-+−]?\d+(?:[.,]\d+)?)\s*%", raw)
    if pct:
        base = parse_number_br(pct.group(1))
        if base is not None:
            dec = _decimals_in(pct.group(1))
            return [(base, dec), (base / 100, dec + 2)]

    lead = _LEADING_NUMBER.match(raw)
    if lead and not re.match(r"^\s*\d+\s*[√(A-Za-z*/^+\-]", raw[lead.end(1):lead.end(1) + 2] or " "):
        candidate = lead.group(1).strip()
        base = parse_number_br(candidate)
        rest = raw[lead.end():].strip()
        if base is not None and not re.match(r"^[√/^*+\-(]|^\d", rest):
            return [(base, _decimals_in(candidate))]

    try:
        value = evaluate(raw)
        if not isinstance(value, tuple):
            results.append((value, 0))
    except SafeMathError:
        pass
    return results


def values_match(value: Any, candidates: list[tuple[Any, int]]) -> bool:
    """``value`` coincide (exato ou arredondado às casas escritas) com algum candidato?"""
    if isinstance(value, tuple):
        return False
    try:
        v = sympy.nsimplify(value) if not value.is_Rational else value
    except (TypeError, ValueError):
        v = value
    for cand, decimals in candidates:
        try:
            if sympy.simplify(v - cand) == 0:
                return True
        except (TypeError, ValueError):
            pass
        try:
            diff = abs(to_float(v) - to_float(cand))
        except (TypeError, ValueError):
            continue
        tolerance = 0.5 * 10 ** (-decimals) * 1.0001 if decimals > 0 else 1e-9 * max(1.0, abs(to_float(cand)))
        if diff <= tolerance:
            return True
    return False


CURRENCY_PREFIX = ("R$", "US$", "€")


def fmt_number(value: float, decimals: int | None = None) -> str:
    """Número no formato brasileiro: vírgula decimal e espaço entre milhares (a partir de 5 dígitos)."""
    if decimals is None:
        decimals = 0 if abs(value - round(value)) < 1e-9 else 2
    integer, _, fraction = f"{abs(value):.{decimals}f}".partition(".")
    if len(integer) >= 5:
        integer = f"{int(integer):,}".replace(",", " ")
    fraction = fraction.rstrip("0")
    text = integer + ("," + fraction if fraction else "")
    return ("-" if value < 0 else "") + text


def with_unit(text: str, unit: str | None) -> str:
    """Anexa a unidade: moedas antes do número (R$ 10), demais depois (10 m); ° e % sem espaço."""
    if not unit:
        return text
    if unit in CURRENCY_PREFIX:
        return f"{unit} {text}"
    return f"{text}{unit}" if unit in ("°", "%") else f"{text} {unit}"
