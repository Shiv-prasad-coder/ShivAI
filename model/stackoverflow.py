"""Answers to coding questions from Stack Overflow (free API, no key).

Used when the knowledge base has no good answer to a "how do I ... in Python"
style question. Shows the top-voted answer of the best-matching question, with
its author, a link and the CC BY-SA license, as Stack Overflow requires.

Without a key the API allows 300 requests a day per IP address (each answer
uses 2), so results are cached.
"""

import html
import re
from functools import lru_cache
from html.parser import HTMLParser

from model.web import _content_words, _get

API = "https://api.stackexchange.com/2.3"
LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"
MAX_CHARS = 2500

TECH_WORDS = {
    "python", "java", "javascript", "js", "typescript", "ts", "c++", "c#", "cpp", "csharp", "golang",
    "rust", "kotlin", "swift", "php", "ruby", "perl", "scala", "dart", "flutter", "sql", "mysql",
    "postgres", "postgresql", "sqlite", "mongodb", "html", "css", "react", "angular", "vue", "node",
    "nodejs", "npm", "pip", "django", "flask", "fastapi", "spring", "pandas", "numpy", "regex",
    "git", "github", "docker", "kubernetes", "linux", "bash", "powershell", "excel", "vba", "json",
    "xml", "csv", "api", "http", "dictionary", "dict", "list", "tuple", "array", "string",
    "function", "class", "loop", "variable", "exception", "error", "compile", "syntax", "lambda",
    "recursion", "thread", "async", "await", "promise", "query", "database", "index", "pointer",
    "jquery", "matplotlib", "selenium", "streamlit", "tensorflow", "pytorch", "android", "ios",
    "dataframe", "int", "integer", "float", "boolean", "object", "method", "module", "import",
    "package", "file", "directory", "script", "code", "program", "debug", "commit", "branch",
}
LANGUAGES = {"python", "javascript", "java", "c#", "c++", "c", "sql", "bash", "php", "ruby", "go",
             "rust", "kotlin", "swift", "typescript", "html", "css", "r", "powershell", "dart"}
_ASKS_HOW = re.compile(
    r"^(how|why|what('s| is) the (difference|best way)|difference between|is it possible|"
    r"can i|can you|is there a way|what does .+ mean)\b|"
    r"\b(error|exception|not working|doesn't work|does not work|fix|traceback|vs\.?|versus)\b")


def is_coding_question(question):
    """True for "how do I sort a dict by value in python", "TypeError: ..." etc."""
    text = question.lower().strip()
    if re.match(r"^[a-z.]*(error|exception)\b:?", text) and len(text.split()) >= 3:
        return True  # a pasted error message: "TypeError: list indices must be ..."
    words = set(re.findall(r"[a-z+#]+", text))
    return bool(words & TECH_WORDS) and bool(_ASKS_HOW.search(text)) and len(words) >= 3


@lru_cache(maxsize=256)
def answer(question):
    """Markdown answer for a coding question, or None."""
    # "... in python" -> search only questions tagged python
    words = re.findall(r"[a-z+#]+", question.lower())
    language = next((w for w in words if w in LANGUAGES and len(w) > 1), None)
    params = {"tagged": language} if language else {}
    found = _get(f"{API}/search/advanced", order="desc", sort="relevance", q=question,
                 site="stackoverflow", accepted="True", answers=1, pagesize=10, **params)
    match = _best_match(question, (found or {}).get("items", []))
    if not match:
        return None
    answers = _get(f"{API}/questions/{match['question_id']}/answers", order="desc",
                   sort="votes", site="stackoverflow", filter="withbody", pagesize=1)
    items = (answers or {}).get("items", [])
    if not items:
        return None
    return format_answer(match, items[0])


def _best_match(question, items):
    """Among results sharing most of the question's words, the most upvoted
    one (the well-known question usually has far more votes than variants)."""
    wanted = _content_words(question) - _IGNORED
    if not wanted:
        return None
    # The words saying what to do ("reverse", "sort", "difference") must be in
    # the title; languages and topics ("python", "string") may be in the tags.
    key = {w for w in wanted if w not in TECH_WORDS and w not in LANGUAGES}
    matching = []
    for item in items:
        title = _content_words(html.unescape(item.get("title", "")))
        tags = {t.lower() for t in item.get("tags", [])}
        overall = _share(wanted, title | tags)
        if overall >= 0.6 and (not key or _share(key, title) >= 0.75):
            matching.append(item)
    return max(matching, key=lambda item: item.get("score", 0), default=None)


_IGNORED = {"way", "best", "using", "use", "possible", "there", "my", "it", "this", "with", "from",
            "into", "should", "would", "could", "get", "make", "doing", "between", "vs", "versus"}


def _share(wanted, found):
    """Share of the wanted words found, allowing word endings to differ
    ("sorting" ~ "sort", "values" ~ "value")."""
    stems = {w[:5] for w in found}
    return sum(w[:5] in stems for w in wanted) / len(wanted)


def format_answer(question_item, answer_item):
    title = html.unescape(question_item.get("title", "Stack Overflow question"))
    link = question_item.get("link") or f"https://stackoverflow.com/q/{question_item.get('question_id')}"
    language = next((tag for tag in question_item.get("tags", []) if tag in LANGUAGES), "")
    body, cut = to_markdown(answer_item.get("body", ""), language)
    author = html.unescape((answer_item.get("owner") or {}).get("display_name", "a Stack Overflow user"))
    answer_link = f"https://stackoverflow.com/a/{answer_item.get('answer_id')}"
    score = answer_item.get("score", 0)
    more = f"\n\n[… read the full answer]({answer_link})" if cut else ""
    return (f"**[{_escape(title)}]({link})**\n\n{body}{more}\n\n"
            f"_[Answer]({answer_link}) by {_escape(author)} on Stack Overflow · "
            f"{score:,} votes · [CC BY-SA]({LICENSE})_")


def _escape(text):
    return re.sub(r"([\[\]*_`])", r"\\\1", text)


class _MarkdownMaker(HTMLParser):
    """Turns a Stack Overflow answer (HTML) into Markdown blocks."""

    def __init__(self, language):
        super().__init__(convert_charrefs=True)
        self.language = language
        self.blocks = []      # finished paragraphs / code blocks
        self.current = []     # text of the paragraph being built
        self.in_pre = False
        self.links = []       # hrefs of open <a> tags
        self.list_depth = 0

    def _end_block(self):
        text = "".join(self.current).strip()
        if text:
            self.blocks.append(text)
        self.current = []

    def handle_starttag(self, tag, attrs):
        if tag == "pre":
            self._end_block()
            self.in_pre = True
            self.current = []
        elif self.in_pre:
            return
        elif tag in ("p", "div", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table"):
            self._end_block()
            if tag in ("ul", "ol"):
                self.list_depth += 1
            if tag.startswith("h"):
                self.current.append("**")
        elif tag == "li":
            self._end_block()
            self.current.append("  " * max(self.list_depth - 1, 0) + "- ")
        elif tag == "br":
            self.current.append("  \n")
        elif tag == "code":
            self.current.append("`")
        elif tag in ("strong", "b"):
            self.current.append("**")
        elif tag in ("em", "i"):
            self.current.append("_")
        elif tag == "a":
            self.links.append(dict(attrs).get("href"))
            self.current.append("[")
        elif tag == "img":
            alt = dict(attrs).get("alt") or "image"
            self.current.append(f"[{alt}]")
        elif tag == "hr":
            self._end_block()

    def handle_endtag(self, tag):
        if tag == "pre":
            code = "".join(self.current).rstrip("\n")
            self.blocks.append(f"```{self.language}\n{code}\n```")
            self.current = []
            self.in_pre = False
        elif self.in_pre:
            return
        elif tag in ("p", "div", "blockquote", "li", "table"):
            self._end_block()
        elif tag in ("ul", "ol"):
            self._end_block()
            self.list_depth = max(self.list_depth - 1, 0)
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.current.append("**")
            self._end_block()
        elif tag == "code":
            self.current.append("`")
        elif tag in ("strong", "b"):
            self.current.append("**")
        elif tag in ("em", "i"):
            self.current.append("_")
        elif tag == "a":
            href = self.links.pop() if self.links else None
            self.current.append(f"]({href})" if href else "]")

    def handle_data(self, data):
        if self.in_pre:
            self.current.append(data)
        else:
            self.current.append(re.sub(r"\s+", " ", data))


def to_markdown(body_html, language=""):
    """(markdown, was_cut): the answer as Markdown, cut to about MAX_CHARS
    at a block boundary (never inside a code block)."""
    maker = _MarkdownMaker(language)
    maker.feed(body_html or "")
    maker.close()
    maker._end_block()
    blocks = [re.sub(r"[ \t]+\n", "\n", b) if not b.startswith("```") else b for b in maker.blocks]
    blocks = [b.replace("[]", "") if not b.startswith("```") else b for b in blocks]

    kept, length = [], 0
    for block in blocks:
        if kept and length + len(block) > MAX_CHARS:
            return "\n\n".join(kept), True
        kept.append(block)
        length += len(block) + 2
    return "\n\n".join(kept), False
