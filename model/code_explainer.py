"""Explain pasted code without an AI model.

Python is analysed exactly with the `ast` module (the code is never run).
JavaScript, Java, C/C++/C#, SQL, HTML and CSS get a structured summary.

    code, language = extract_code(message)   # None if the message isn't code
    markdown = explain(code, language)
"""

import ast
import re
import textwrap

LANGUAGE_NAMES = {
    "python": "Python", "javascript": "JavaScript", "java": "Java", "c": "C/C++",
    "csharp": "C#", "sql": "SQL", "html": "HTML", "css": "CSS",
}
FENCE = re.compile(r"```\s*([\w+#-]*)\s*\n(.*?)```", re.DOTALL)
INSTRUCTION = re.compile(
    r"^\s*(?:please\s+|pls\s+|can you\s+|could you\s+)?"
    r"(?:explain|describe|check|review|analy[sz]e|read|debug|what does|tell me what|help me understand)"
    r"[^\n:]{0,60}?(?:code|program|script|function|query|this|it|snippet)?\s*(?:does|do)?\s*[:\-?]?\s*\n?",
    re.IGNORECASE,
)
FENCE_LANGS = {"py": "python", "python": "python", "js": "javascript", "javascript": "javascript",
               "ts": "javascript", "typescript": "javascript", "java": "java", "c": "c",
               "cpp": "c", "c++": "c", "cs": "csharp", "csharp": "csharp", "c#": "csharp",
               "sql": "sql", "html": "html", "css": "css"}


# ------------------------------------------------------------- detection --

def detect_language(code):
    """Best guess at the language of a snippet, or None if it isn't code."""
    text = code.strip()
    if not text:
        return None

    if re.search(r"<(html|head|body|div|p|a|span|h[1-6]|ul|li|form|input|img|table|script|style)\b[^>]*>",
                 text, re.I) and re.search(r"</\w+>|/>", text):
        return "html"
    if re.match(r"\s*(select|insert\s+into|update|delete\s+from|create\s+(table|database|index|view)|"
                r"alter\s+table|drop\s+(table|database))\b", text, re.I) and re.search(
                r"\b(from|into|set|values|table|where|database|index|view)\b", text, re.I) and (
            # "update me on the news from today" and "select the best phone from
            # these" are English: real SQL has capital keywords or SQL symbols
            re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\b", text)
            or re.search(r"[*,=;()]|\b(where|join|group\s+by|order\s+by|values|set)\b", text, re.I)
            or "\n" in text):
        return "sql"
    if re.search(r"#include\s*<|\bint\s+main\s*\(|\bstd::|\bprintf\s*\(|\bcout\s*<<|\bscanf\s*\(", text):
        return "c"
    if re.search(r"\bnamespace\s+\w+|\bConsole\.Write(Line)?\s*\(|\busing\s+System\b", text):
        return "csharp"
    if re.search(r"\bpublic\s+(static\s+)?(class|void|int|String)\b|\bSystem\.out\.print|"
                 r"\bString\[\]\s+args\b", text):
        return "java"
    if re.search(r"\b(function\s+\w*\s*\(|const\s+\w+\s*=|let\s+\w+\s*=|var\s+\w+\s*=|"
                 r"console\.log\s*\(|document\.\w+|=>\s*[{(]?|require\s*\(|"
                 r"export\s+(default|const|let|var|function|class|async|\{))", text):
        if not _parses_as_python(text) or re.search(r"console\.log|=>|function\s", text):
            return "javascript"
    if re.match(r"\s*([.#]?[\w-]+[\w\s.#:>-]*)\{[^{}]*:[^{}]*;?[^{}]*\}", text) and ";" in text:
        return "css"
    if _looks_like_python(text):
        return "python"
    return None


def _parses_as_python(text):
    try:
        ast.parse(text)
        return True
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False


def _looks_like_python(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    if not tree.body:
        return False
    # "python", "hello", "42" parse as Python but are not code
    meaningful = [n for n in tree.body
                  if not (isinstance(n, ast.Expr) and isinstance(n.value, (ast.Name, ast.Constant)))]
    if not meaningful:
        return False
    # "Q: what is python", "Note: call mom" parse as bare type annotations
    if all(isinstance(n, ast.AnnAssign) and n.value is None for n in meaningful):
        return False
    # "Einstein(1879)", "Python(language)" are names with a note, not code
    if len(tree.body) == 1 and _is_name_with_note(tree.body[0]):
        return False
    code_marks = re.search(r"[=():\[\]{}]|^\s*(def|class|import|from|for|while|if|return|print)\b",
                           text, re.M)
    return bool(code_marks)


def _is_name_with_note(node):
    """Capitalised word followed by one plain word or number in brackets."""
    if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)):
        return False
    call = node.value
    return (isinstance(call.func, ast.Name) and call.func.id[:1].isupper()
            and not call.keywords and len(call.args) == 1
            and (isinstance(call.args[0], ast.Name)
                 or (isinstance(call.args[0], ast.Constant)
                     and isinstance(call.args[0].value, (int, float)))))


def extract_code(message):
    """(code, language) if the message contains code, else (None, None).

    Handles ```fenced``` blocks, "explain this code: <code>", and raw pasted code.
    """
    fence = FENCE.search(message)
    if fence:
        hint = FENCE_LANGS.get(fence.group(1).lower())
        code = fence.group(2).strip("\n")
        return code, hint or detect_language(code) or "python"

    candidates = [message]
    stripped = INSTRUCTION.sub("", message, count=1)
    if stripped != message:
        candidates.insert(0, stripped)
    first_line = message.split("\n")[0]
    # "explain this code: x = 1" -> "x = 1" (only when an instruction comes first)
    if ":" in first_line and re.search(
            r"\b(explain|code|program|script|snippet|this|check|review|debug|what does)\b",
            first_line.split(":", 1)[0], re.I):
        candidates.insert(0, message.split(":", 1)[1])

    for candidate in candidates:
        candidate = textwrap.dedent(candidate.strip("\n"))
        if "\n" not in candidate:
            candidate = candidate.strip()
        if len(candidate.strip()) < 4:
            continue
        language = detect_language(candidate) or _broken_python(candidate)
        if language:
            return candidate, language
    return None, None


def _broken_python(text):
    """Python with a syntax error (so it can be pointed out), or None."""
    if _parses_as_python(text):
        return None
    if re.search(r"^\s*(def\s+\w+\s*\(|class\s+\w+\s*[(:]|import\s+\w+|from\s+\w+\s+import\b|"
                 r"print\s*\(|elif\b|except\b)", text, re.M):
        return "python"
    return None


# --------------------------------------------------------------- Python --

COMPARE_WORDS = {
    ast.Eq: "equals", ast.NotEq: "is not equal to", ast.Lt: "is less than",
    ast.LtE: "is at most", ast.Gt: "is greater than", ast.GtE: "is at least",
    ast.In: "is in", ast.NotIn: "is not in", ast.Is: "is", ast.IsNot: "is not",
}


def _src(node, limit=60):
    try:
        text = ast.unparse(node)
    except Exception:
        return "…"
    text = re.sub(r"\s+", " ", text)
    return f"`{text if len(text) <= limit else text[:limit - 1] + '…'}`"


def _condition(node):
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in COMPARE_WORDS:
        return f"{_src(node.left)} {COMPARE_WORDS[type(node.ops[0])]} {_src(node.comparators[0])}"
    if isinstance(node, ast.BoolOp):
        joiner = " and " if isinstance(node.op, ast.And) else " or "
        return joiner.join(_condition(v) for v in node.values)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return f"{_condition(node.operand)} is not true"
    return _src(node)


def _call_name(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return f"{_src(func.value, 25).strip('`')}.{func.attr}"
    return None


def _describe_call(call):
    name = _call_name(call) or "a function"
    args = ", ".join(_src(a, 30) for a in call.args[:3])
    if name == "print":
        return f"prints {args or 'an empty line'}"
    if name == "input":
        return f"asks the user to type something{(' with the prompt ' + args) if args else ''}"
    if name.endswith(".append"):
        return f"adds {args} to the end of `{name[:-7]}`"
    if name == "open":
        return f"opens the file {args}"
    return f"calls `{name}()`" + (f" with {args}" if args else "")


def _describe_statement(node, depth=0, function_name=None):
    """One plain-English sentence for a statement (and short summaries of blocks)."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        names = ", ".join(f"`{a.name}`" + (f" (as `{a.asname}`)" if a.asname else "") for a in node.names)
        if isinstance(node, ast.ImportFrom):
            return f"Imports {names} from the `{node.module}` module."
        return f"Imports the {names} module{'s' if len(node.names) > 1 else ''}."

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return _describe_function(node)

    if isinstance(node, ast.ClassDef):
        bases = ", ".join(_src(b, 30) for b in node.bases)
        methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        text = f"Defines a class `{node.name}`" + (f" that inherits from {bases}" if bases else "")
        if methods:
            text += " with the method" + ("s " if len(methods) > 1 else " ") + ", ".join(
                f"`{m}()`" for m in methods)
        doc = ast.get_docstring(node)
        return text + "." + (f" Its description says: _{_first_line(doc)}_" if doc else "")

    if isinstance(node, ast.Assign):
        targets = ", ".join(_src(t, 30) for t in node.targets)
        if isinstance(node.value, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            gen = node.value.generators[0]
            return (f"Builds {targets} by taking {_src(node.value.elt, 30)} for each "
                    f"{_src(gen.target, 20)} in {_src(gen.iter, 30)}"
                    + (f" where {_condition(gen.ifs[0])}" if gen.ifs else "") + ".")
        if isinstance(node.value, ast.Call):
            return f"Stores the result of {_describe_call(node.value).replace('calls ', '', 1)} in {targets}."
        return f"Sets {targets} to {_src(node.value)}."

    if isinstance(node, ast.AnnAssign):
        return f"Declares {_src(node.target)} as {_src(node.annotation)}" + (
            f" and sets it to {_src(node.value)}." if node.value else ".")

    if isinstance(node, ast.AugAssign):
        ops = {ast.Add: "Adds", ast.Sub: "Subtracts", ast.Mult: "Multiplies", ast.Div: "Divides"}
        verb = ops.get(type(node.op))
        if verb == "Adds":
            return f"Adds {_src(node.value)} to {_src(node.target)}."
        if verb == "Subtracts":
            return f"Subtracts {_src(node.value)} from {_src(node.target)}."
        return f"Updates {_src(node.target)} using {_src(node, 40)}."

    if isinstance(node, ast.For):
        inner = _summarize_block(node.body, depth)
        return (f"Loops over {_src(node.iter)}, calling each item {_src(node.target, 25)}"
                + (f", and {inner}" if inner else "") + ".")

    if isinstance(node, ast.While):
        inner = _summarize_block(node.body, depth)
        return f"Repeats while {_condition(node.test)}" + (f": {inner}" if inner else "") + "."

    if isinstance(node, ast.If):
        if (isinstance(node.test, ast.Compare) and _src(node.test.left) == "`__name__`"):
            inner = _summarize_block(node.body, depth)
            return f"When the file is run directly (not imported), it {inner or 'runs the main code'}."
        text = f"Checks whether {_condition(node.test)}"
        inner = _summarize_block(node.body, depth)
        if inner:
            text += f"; if so, it {inner}"
        if node.orelse:
            other = _summarize_block(node.orelse, depth)
            if other:
                text += f"; otherwise it {other}"
        return text + "."

    if isinstance(node, ast.Try):
        errors = []
        for handler in node.handlers:
            errors.append(_src(handler.type, 30) if handler.type else "any error")
        inner = _summarize_block(node.body, depth)
        return (f"Tries to run this: {inner or 'some code'}. If " + " or ".join(errors)
                + " happens, it handles the error instead of crashing.")

    if isinstance(node, ast.With):
        items = ", ".join(_src(i.context_expr, 40) + (f" as {_src(i.optional_vars, 20)}" if i.optional_vars else "")
                          for i in node.items)
        inner = _summarize_block(node.body, depth)
        return f"Opens {items} (closing it automatically afterwards)" + (f" and {inner}" if inner else "") + "."

    if isinstance(node, ast.Return):
        return f"Returns {_src(node.value)}." if node.value else "Returns without a value."

    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        return _describe_call(node.value).capitalize() + "."

    if isinstance(node, ast.Raise):
        return f"Raises an error: {_src(node.exc)}." if node.exc else "Re-raises the current error."

    if isinstance(node, (ast.Break, ast.Continue, ast.Pass)):
        return {ast.Break: "Stops the loop.", ast.Continue: "Skips to the next loop round.",
                ast.Pass: "Does nothing (placeholder)."}[type(node)]

    return f"Runs {_src(node)}."


def _summarize_block(body, depth):
    """Short summary of what a block does: 'prints `x` and returns `y`'."""
    if depth > 1:
        return ""
    parts = []
    for node in body[:3]:
        sentence = _describe_statement(node, depth + 1)
        sentence = sentence.rstrip(".")
        parts.append(sentence[:1].lower() + sentence[1:])
    if len(body) > 3:
        parts.append(f"{len(body) - 3} more step{'s' if len(body) > 4 else ''}")
    return ", then ".join(parts)


def _describe_function(node):
    args = [a.arg for a in node.args.args]
    if node.args.vararg:
        args.append("*" + node.args.vararg.arg)
    if node.args.kwarg:
        args.append("**" + node.args.kwarg.arg)

    kind = "an async function" if isinstance(node, ast.AsyncFunctionDef) else "a function"
    text = f"Defines {kind} `{node.name}({', '.join(args)})`"
    doc = ast.get_docstring(node)
    if doc:
        text += f". Its description says: _{_first_line(doc)}_"

    steps = [_describe_statement(n, 1, node.name) for n in node.body
             if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    if steps:
        text += ". Inside, it:\n" + "\n".join(f"    - {s}" for s in steps[:8])
        if len(steps) > 8:
            text += f"\n    - …and {len(steps) - 8} more steps"

    calls_itself = any(isinstance(n, ast.Call) and _call_name(n) == node.name for n in ast.walk(node))
    if calls_itself:
        text += f"\n    - 🔁 It is **recursive**: `{node.name}` calls itself to solve a smaller version of the problem."
    return text


def _python_tips(tree, code):
    tips = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            tips.append("A bare `except:` catches *every* error, even typos. Catch a specific error such as `except ValueError:`.")
        if isinstance(node, ast.Compare) and any(isinstance(op, (ast.Eq, ast.NotEq)) for op in node.ops) and any(
                isinstance(c, ast.Constant) and c.value is None for c in node.comparators):
            tips.append("Use `is None` / `is not None` instead of `== None`.")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for default in node.args.defaults:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    tips.append(f"`{node.name}` has a mutable default argument (`[]`/`{{}}`). It is shared between calls; use `None` instead.")
            if len(node.body) > 40:
                tips.append(f"`{node.name}` is long ({len(node.body)} statements). Consider splitting it into smaller functions.")
        if isinstance(node, ast.Call) and _call_name(node) == "eval":
            tips.append("`eval()` runs any text as code, which is unsafe with user input.")
        if isinstance(node, ast.Call) and _call_name(node) == "open" and not any(
                isinstance(p, ast.With) for p in ast.walk(tree)):
            tips.append("Open files with `with open(...) as f:` so they are always closed.")
    if re.search(r"^\t+ +|^ +\t+", code, re.M):
        tips.append("The code mixes tabs and spaces for indentation.")
    return list(dict.fromkeys(tips))[:4]


def _first_line(text):
    lines = text.strip().splitlines()
    return lines[0] if lines else ""


def explain_python(code):
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return (f"This looks like **Python**, but it has a **syntax error** on line {error.lineno}: "
                f"_{error.msg}_.\n\n```python\n{(error.text or '').rstrip()}\n```\n"
                "Check for a missing `:` , bracket, quote or wrong indentation.")
    except (ValueError, RecursionError, MemoryError):
        return "This code is too large or too deeply nested for me to read."

    functions =[n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    lines = len([l for l in code.splitlines() if l.strip()])

    overview = [f"{lines} line{'s' if lines != 1 else ''}"]
    if functions:
        overview.append(f"{len(functions)} function{'s' if len(functions) > 1 else ''}")
    if classes:
        overview.append(f"{len(classes)} class{'es' if len(classes) > 1 else ''}")
    if imports:
        overview.append(f"{len(imports)} import{'s' if len(imports) > 1 else ''}")

    parts = [f"### 🐍 Python code: {', '.join(overview)}", "**Step by step:**"]
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            parts.append(f"- **Line {node.lineno}:** A description (docstring): _{_first_line(node.value.value)}_")
            continue
        start, end = node.lineno, getattr(node, "end_lineno", node.lineno)
        where = f"Line {start}" if start == end else f"Lines {start}–{end}"
        parts.append(f"- **{where}:** {_describe_statement(node)}")

    tips = _python_tips(tree, code)
    if tips:
        parts.append("**💡 Tips:**\n" + "\n".join(f"- {t}" for t in tips))
    parts.append("_I analysed the code's structure without running it._")
    return "\n\n".join(parts)


# -------------------------------------------------------- other languages --

def explain_sql(code):
    statements = [s.strip() for s in code.split(";") if s.strip()]
    parts = [f"### 🗄️ SQL: {len(statements)} statement{'s' if len(statements) != 1 else ''}"]
    for i, sql in enumerate(statements, 1):
        flat = re.sub(r"\s+", " ", sql)
        lower = flat.lower()
        if lower.startswith("select"):
            cols = re.search(r"select\s+(distinct\s+)?(.*?)\s+from\s", flat, re.I)
            table = re.search(r"\bfrom\s+([\w.]+)", flat, re.I)
            text = (f"Reads {'unique ' if cols and cols.group(1) else ''}"
                    f"{'all columns' if cols and cols.group(2).strip() == '*' else f'`{cols.group(2).strip()}`' if cols else 'data'}"
                    f" from the `{table.group(1) if table else '?'}` table")
            for join in re.findall(r"\b((?:inner|left|right|full|cross)?\s*join)\s+([\w.]+)\s+(?:\w+\s+)?on\s+(.+?)(?=\s+(?:inner|left|right|full|cross|join|where|group|order|having|limit)\b|$)", flat, re.I):
                text += f", combined ({join[0].strip().upper()}) with `{join[1]}` where {join[2].strip()}"
            where = re.search(r"\bwhere\s+(.+?)(?=\s+(group|order|having|limit)\b|$)", flat, re.I)
            if where:
                text += f", keeping only rows where `{where.group(1).strip()}`"
            group = re.search(r"\bgroup by\s+(.+?)(?=\s+(having|order|limit)\b|$)", flat, re.I)
            if group:
                text += f", grouped by `{group.group(1).strip()}`"
            having = re.search(r"\bhaving\s+(.+?)(?=\s+(order|limit)\b|$)", flat, re.I)
            if having:
                text += f" (only groups where `{having.group(1).strip()}`)"
            order = re.search(r"\border by\s+(.+?)(?=\s+limit\b|$)", flat, re.I)
            if order:
                text += f", sorted by `{order.group(1).strip()}`"
            limit = re.search(r"\blimit\s+(\d+)", flat, re.I)
            if limit:
                text += f", returning at most {limit.group(1)} rows"
            text += "."
        elif lower.startswith("insert"):
            table = re.search(r"insert\s+into\s+([\w.]+)", flat, re.I)
            text = f"Adds a new row to the `{table.group(1) if table else '?'}` table."
        elif lower.startswith("update"):
            table = re.search(r"update\s+([\w.]+)", flat, re.I)
            sets = re.search(r"\bset\s+(.+?)(?=\s+where\b|$)", flat, re.I)
            where = re.search(r"\bwhere\s+(.+)$", flat, re.I)
            text = (f"Changes `{sets.group(1).strip() if sets else '?'}` in the `{table.group(1) if table else '?'}` table"
                    + (f" for rows where `{where.group(1).strip()}`." if where else
                       " for **every row** ⚠️ (there is no WHERE clause)."))
        elif lower.startswith("delete"):
            table = re.search(r"from\s+([\w.]+)", flat, re.I)
            where = re.search(r"\bwhere\s+(.+)$", flat, re.I)
            text = (f"Deletes rows from the `{table.group(1) if table else '?'}` table"
                    + (f" where `{where.group(1).strip()}`." if where else ": **all rows** ⚠️ (no WHERE clause)."))
        elif lower.startswith("create table"):
            table = re.search(r"create table\s+(?:if not exists\s+)?([\w.]+)", flat, re.I)
            cols = re.search(r"\((.*)\)", flat)
            names = [c.strip().split()[0] for c in (cols.group(1).split(",") if cols else [])
                     if c.strip() and not re.match(r"(primary|foreign|unique|constraint|key)\b", c.strip(), re.I)]
            text = f"Creates a table `{table.group(1) if table else '?'}`" + (
                f" with the columns {', '.join(f'`{n}`' for n in names)}." if names else ".")
        else:
            text = f"Runs `{flat[:60]}`."
        parts.append(f"{i}. {text}")
    return "\n\n".join(parts)


def explain_html(code):
    tags = re.findall(r"<\s*([a-zA-Z][\w-]*)", code)
    counts = {}
    for tag in tags:
        counts[tag.lower()] = counts.get(tag.lower(), 0) + 1
    title = re.search(r"<title>(.*?)</title>", code, re.I | re.S)
    headings = re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>", code, re.I | re.S)
    parts = [f"### 🌐 HTML: {len(tags)} tags"]
    if title:
        parts.append(f"- Page title: **{title.group(1).strip()}**")
    if headings:
        parts.append("- Headings: " + ", ".join(f"_{re.sub('<[^>]+>', '', h).strip()}_" for h in headings[:5]))
    meaning = {"a": "links", "img": "images", "form": "forms", "input": "input fields",
               "button": "buttons", "table": "tables", "ul": "bullet lists", "ol": "numbered lists",
               "p": "paragraphs", "div": "sections (div)", "script": "scripts", "style": "style blocks",
               "nav": "navigation bars", "video": "videos"}
    found = [f"{counts[t]} {meaning[t]}" for t in meaning if t in counts]
    if found:
        parts.append("- Contains: " + ", ".join(found))
    links = re.findall(r'href="([^"]+)"', code)
    if links:
        parts.append("- Links to: " + ", ".join(f"`{l}`" for l in links[:5]))
    return "\n".join(parts)


def explain_generic(code, language):
    name = LANGUAGE_NAMES.get(language, language)
    lines = [l for l in code.splitlines() if l.strip()]
    parts = [f"### 💻 {name} code: {len(lines)} line{'s' if len(lines) != 1 else ''}"]

    classes = re.findall(r"\bclass\s+(\w+)", code)
    if classes:
        parts.append("- **Classes:** " + ", ".join(f"`{c}`" for c in dict.fromkeys(classes)))

    functions = []
    functions += re.findall(r"\bfunction\s+(\w+)\s*\(([^)]*)\)", code)
    functions += re.findall(r"\b(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?\(?([\w\s,]*)\)?\s*=>", code)
    functions += [(n, a) for n, a in re.findall(
        r"\b(?:public|private|protected|static|final|void|int|float|double|char|bool|boolean|String|auto|long|[A-Z]\w*)"
        r"(?:\s+(?:static|final|void|int|float|double|char|bool|boolean|String|long|[A-Z]\w*(?:<[^>]*>)?))*\s+(\w+)\s*\(([^)]*)\)\s*(?:throws\s+\w+\s*)?\{",
        code) if n not in ("if", "for", "while", "switch", "catch", "return")]
    if functions:
        parts.append("- **Functions:** " + ", ".join(
            f"`{n}({re.sub(r'\s+', ' ', a.strip())})`" for n, a in dict(functions).items()))

    features = []
    loops = len(re.findall(r"\b(for|while|forEach|do)\b\s*[({]?", code))
    if loops:
        features.append(f"{loops} loop{'s' if loops > 1 else ''}")
    ifs = len(re.findall(r"\bif\s*\(", code))
    if ifs:
        features.append(f"{ifs} condition{'s' if ifs > 1 else ''} (`if`)")
    prints = re.findall(r"(console\.log|System\.out\.println|System\.out\.print|printf|cout|Console\.WriteLine)\s*(?:\(|<<)\s*([^;)]*)", code)
    if prints:
        features.append(f"prints output with `{prints[0][0]}`")
    if re.search(r"\b(try|catch)\b", code):
        features.append("handles errors with `try`/`catch`")
    if re.search(r"\b(async|await|Promise|fetch)\b", code):
        features.append("uses asynchronous code (`async`/`await`/`fetch`)")
    if re.search(r"\b(new\s+\w+)", code):
        features.append("creates objects with `new`")
    if features:
        parts.append("- **It uses:** " + ", ".join(features))

    if language == "c" and re.search(r"\bint\s+main\s*\(", code):
        parts.append("- The program starts running in `main()`.")
    if language == "java" and re.search(r"static\s+void\s+main\s*\(", code):
        parts.append("- The program starts running in `main(String[] args)`.")
    parts.append("_For other languages I give a structural summary. Paste Python or SQL for a "
                 "step-by-step walkthrough._")
    return "\n".join(parts)


def explain(code, language=None):
    language = language or detect_language(code) or "python"
    if language == "python":
        return explain_python(code)
    if language == "sql":
        return explain_sql(code)
    if language == "html":
        return explain_html(code)
    return explain_generic(code, language)
