"""Arithmetic from text or dictation, without executing Python or shell expressions."""

from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
import re

from jane.core.russian import read_number

PREFIX = re.compile(
    r"^(?:сколько (?:будет|получится)|чему (?:равно|равен|равна)|"
    r"посчитай|рассчитай|вычисли|/calc)(?:[,:\s]+|$)"
)
OPERATORS = (
    (r"\b(?:умножить|умножь|помножить) на\b", "*"),
    (r"\b(?:разделить|раздели|поделить|подели) на\b", "/"),
    (r"\b(?:в квадрате|во второй степени)\b", "^2"),
    (r"\b(?:в кубе|в третьей степени)\b", "^3"),
    (r"\bв степени\b", "^"),
    (r"\b(?:процент|процента|процентов)\b", "%"),
    (r"\bплюс\b", "+"),
    (r"\bминус\b", "-"),
    (r"(?<=\d)\s*[хx]\s*(?=\d)", "*"),
)
TOKEN = re.compile(r"[0-9]+(?:[.,][0-9]+)?|[а-я]+|[^\s]")
ERROR = "Не поняла пример. Попробуй «(12 + 8) / 5» или «двадцать процентов от 150»."
LIMIT = "Слишком сложный пример для встроенного калькулятора."


@dataclass(frozen=True)
class Result:
    value: Fraction
    expression: str

    @property
    def formatted(self):
        v = self.value
        if v.denominator == 1:
            return str(v.numerator)
        with localcontext() as context:
            context.prec = 14
            result = Decimal(v.numerator) / Decimal(v.denominator)
            text = format(result, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text.replace(".", ",") + ("…" if Fraction(result) != v else "")

    def answer(self):
        op = "≈" if self.formatted.endswith("…") else "="
        return f"{self.expression} {op} {self.formatted}"


def bounded(value):
    if max(abs(value.numerator).bit_length(), value.denominator.bit_length()) > 180:
        raise ValueError(LIMIT)
    return value


class Expression:
    """Recursive descent: sum, product, unary sign, power, primary."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.i = 0

    def take(self, word):
        if self.i < len(self.tokens) and self.tokens[self.i] == word:
            self.i += 1
            return True
        return False

    def sum(self):
        value = self.product()
        while True:
            if self.take("+"):
                value = bounded(value + self.product())
            elif self.take("-"):
                value = bounded(value - self.product())
            else:
                return value

    def product(self):
        value = self.unary()
        while True:
            if self.take("*"):
                value = bounded(value * self.unary())
            elif self.take("/"):
                divisor = self.unary()
                if not divisor:
                    raise ValueError("На ноль делить нельзя.")
                value = bounded(value / divisor)
            else:
                return value

    def unary(self):
        if self.take("-"):
            return -self.unary()
        if self.take("+"):
            return self.unary()
        if self.take("("):
            value = self.sum()
            if not self.take(")"):
                raise ValueError(ERROR)
        else:
            value, self.i = read_number(self.tokens, self.i)
            if value is None:
                raise ValueError(ERROR)
        if self.take("^"):
            exponent = self.unary()
            if exponent.denominator != 1 or abs(exponent) > 12:
                raise ValueError("Поддерживаю целые степени от −12 до 12.")
            if not value and exponent <= 0:
                raise ValueError("Для нуля укажи положительную степень.")
            value = bounded(value ** int(exponent))
        return value


def evaluate(text):
    """Require the entire expression to match. Never evaluate fragments of a question."""
    if len(text) > 240:
        raise ValueError(LIMIT)
    text = text.strip().replace("×", "*").replace("÷", "/").replace("−", "-")
    text = re.sub(r",\s+(?=(?:плюс|минус|умножить|разделить|поделить)\b)", " ", text)
    for pattern, symbol in OPERATORS:
        text = re.sub(pattern, symbol, text)
    tokens = TOKEN.findall(text)
    if len(tokens) > 64:
        raise ValueError(LIMIT)
    if "%" in tokens and ("от" not in tokens or tokens.count("%") != 1):
        raise ValueError("Укажи основание процента, например «15% от 200».")
    if "%" in tokens and any(op in tokens[:tokens.index("%")] for op in ("+", "-", "/", "*")):
        raise ValueError("Введи один процент, например «15% от 200».")
    parser = Expression(tokens)
    value = parser.sum()
    if parser.take("%"):
        value /= 100
        if not parser.take("от"):
            raise ValueError(ERROR)
        value = bounded(value * parser.sum())
    if parser.i != len(tokens):
        raise ValueError(ERROR)
    display = text.replace("*", "×").replace("/", "÷")
    return Result(bounded(value), display)


def calculate(phrase):
    """Return None for prose and follow-up questions that need the language model."""
    prefix = PREFIX.match(phrase)
    text = phrase[prefix.end():] if prefix else phrase
    strict = phrase.startswith("/calc")
    if not strict and not (
        re.search(r"\b(?:плюс|минус|умножить|разделить|поделить|процент(?:а|ов)?|в квадрате|в кубе|в степени)\b", text)
        or re.search(r"[0-9)]\s*[+−×÷*/^%хx-]", text)
    ):
        return None
    if not strict and not prefix and re.fullmatch(r"\d{1,4}[-/]\d{1,2}[-/]\d{1,4}", text):
        return None
    try:
        return evaluate(text)
    except ValueError as exc:
        if prefix and re.search(r"[\w][?!]\s*\d", text):
            raise ValueError("Не уверена в записи числа. Введи пример цифрами.") from exc
        # Keep natural requests such as «объясни, почему 2 + 2 = 4» in the chat.
        if prefix and re.fullmatch(r"\w+\s+(?:умножить|разделить|поделить) на [\d,]+", text):
            raise ValueError("Не разобрала первое число. Повтори пример или введи его цифрами.") from exc
        if not strict and str(exc) == ERROR and re.search(r"[а-яa-z]", text):
            return None
        raise
