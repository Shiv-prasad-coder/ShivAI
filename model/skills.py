"""Built-in skills for questions a fixed dataset can't answer (units, math, date/time)."""

import ast
import operator
import re
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from model.units import unit_answer

_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_WORD_OPERATORS = [
    (r"\bmultiplied by\b|\btimes\b|\bx\b", "*"),
    (r"\bdivided by\b|\bover\b", "/"),
    (r"\bplus\b|\badd\b", "+"),
    (r"\bminus\b|\bsubtract\b", "-"),
    (r"\bto the power of\b|\^", "**"),
    (r"\bmod\b|\bmodulo\b", "%"),
]


def _evaluate(node):
    """Safely evaluate an arithmetic AST (numbers and + - * / // % ** only)."""
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)

    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value

    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        left, right = _evaluate(node.left), _evaluate(node.right)

        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent too large")

        return _OPERATORS[type(node.op)](left, right)

    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_evaluate(node.operand))

    raise ValueError("Unsupported expression")


def _math_answer(question):
    text = question.lower()

    for pattern, symbol in _WORD_OPERATORS:
        text = re.sub(pattern, f" {symbol} ", text)

    # Keep only the arithmetic part of the sentence
    expression = "".join(re.findall(r"[0-9.+\-*/%() ]", text)).strip()

    # Must contain a number, an operator and another number
    if not re.search(r"\d\s*(\*\*|[+\-*/%])\s*[\d(]", expression):
        return None

    try:
        result = _evaluate(ast.parse(expression, mode="eval"))
    except ZeroDivisionError:
        return "You can't divide by zero."
    except (SyntaxError, ValueError, TypeError, OverflowError):
        return None

    if isinstance(result, float) and result.is_integer():
        result = int(result)
    elif isinstance(result, float):
        result = round(result, 6)

    expression = " ".join(expression.split())
    return f"{expression} = {result}"


def _datetime_answer(question, tz=None):
    text = question.lower().strip(" ?!.")
    now = _now_in(tz)

    # Only short, direct questions ("what time is it?"), so that
    # "how do I format a date in Python" still goes to the knowledge base.
    if len(text.split()) > 7:
        return None
    # "time in London" is for the world clock, not the local time
    if re.search(r"\b(?:in|at)\s+[a-z]", text) and not re.search(r"\b(?:in|at)\s+(?:here|india)\b", text):
        return None

    if re.search(r"\b(what time|current time|time now|time is it)\b", text):
        return f"It is {now.strftime('%I:%M %p').lstrip('0')}."

    if re.search(r"\b(what day|which day|day is it|day today)\b", text):
        return f"Today is {now.strftime('%A')}."

    if re.search(
        r"^(what('s| is) )?(the |today'?s )?date( today)?$|^what is today$",
        text,
    ):
        return f"Today is {now.strftime('%A, %d %B %Y')}."

    if re.search(r"\b(what year|which year|current year)\b", text):
        return f"It is {now.year}."

    return None


def _now_in(tz):
    """Current time in the visitor's timezone (e.g. "Asia/Kolkata"), or the
    computer's own time if unknown. (The live server's own clock is UTC.)"""
    if tz:
        try:
            return datetime.now(ZoneInfo(tz))
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return datetime.now()


def skill_answer(question, tz=None):
    """Return an answer string if a built-in skill handles the question, else None.
    tz: the visitor's timezone name, so "what time is it" uses their clock."""
    return unit_answer(question) or _math_answer(question) or _datetime_answer(question, tz)


if __name__ == "__main__":
    for q in [
        "what is 25*4", "12 plus 30", "(3+5)*2", "what is 10 divided by 4",
        "2^10", "what is 5/0", "what time is it", "what is the date today",
        "what day is it", "what is python", "hi", "explain 3-tier architecture",
        "what is http 404", "how do i format a date in python", "date",
        "what's the date", "today's date",
    ]:
        print(f"{q!r:32} -> {skill_answer(q)}")
