"""Answer questions about uploaded files (PDF, Word, text, code, CSV).

No AI service is used: text is extracted, split into sentences, and the
sentences most similar to the question (TF-IDF) are returned.
"""

import csv
import io
import math
import re
from collections import Counter

from model.retrieval import STOPWORDS, _features

TEXT_EXTENSIONS = {
    "txt", "md", "csv", "json", "log", "xml", "html", "css", "yaml", "yml",
    "sql", "py", "js", "ts", "java", "c", "cpp", "h", "cs", "go", "rb", "sh",
}
DOCUMENT_EXTENSIONS = {"pdf", "docx"} | TEXT_EXTENSIONS

MIN_ANSWER_SCORE = 0.12


def extension(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def extract_text(name, data):
    """Return (text, pages) for a file given its name and raw bytes."""
    ext = extension(name)

    if ext == "pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages), len(pages)

    if ext == "docx":
        import docx

        document = docx.Document(io.BytesIO(data))
        parts = [p.text for p in document.paragraphs if p.text.strip()]

        for table in document.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))

        return "\n".join(parts), None

    if ext in TEXT_EXTENSIONS:
        return data.decode("utf-8", errors="replace"), None

    raise ValueError(f"Unsupported file type: .{ext}")


# Split after . ! ? but not after abbreviations like "r.", "Dr.", "St.", "e.g.", "U.S."
SENTENCE_END = re.compile(
    r"(?<![\s(.][A-Za-z]\.)(?<!\b(?:Mr|Dr|St|Jr|Sr|Ms|vs|No|Co|Mt|ca|ft)\.)(?<!\bMrs\.)"
    r"(?<!\blit\.)(?<!\best\.)(?<!\bapprox\.)"
    r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])"
)


def _split_sentences(text):
    sentences = []

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue

        for part in SENTENCE_END.split(line):
            part = part.strip()
            if len(re.findall(r"[A-Za-z0-9]+", part)) >= 2:
                sentences.append(part)

    return sentences


class Document:
    def __init__(self, name, data):
        self.name = name
        self.size = len(data)
        self.text, self.pages = extract_text(name, data)
        self.sentences = _split_sentences(self.text)
        self.words = re.findall(r"[A-Za-z0-9']+", self.text)
        self.table = self._read_table(data) if extension(name) == "csv" else None

        if not self.sentences:
            raise ValueError(
                "No readable text found. (Scanned PDFs are images, "
                "and I can't read text inside images.)"
            )

        features = [_features(s) for s in self.sentences]

        frequency = Counter()
        for f in features:
            frequency.update(f.keys())

        total = len(self.sentences)
        self.idf = {
            term: math.log((1 + total) / (1 + count)) + 1
            for term, count in frequency.items()
        }
        self.vectors = [self._vectorize(f) for f in features]

    @staticmethod
    def _read_table(data):
        rows = list(csv.reader(io.StringIO(data.decode("utf-8", errors="replace"))))
        return rows if rows else None

    def _vectorize(self, features):
        vector = {
            term: count * self.idf[term]
            for term, count in features.items()
            if term in self.idf
        }
        norm = math.sqrt(sum(v * v for v in vector.values())) or 1.0
        return {term: v / norm for term, v in vector.items()}

    # ----- answers -------------------------------------------------------

    def search(self, question, top_n=3):
        """Return (best_score, [sentences in document order])."""
        query = self._vectorize(_features(question))

        scored = sorted(
            (
                (sum(w * vec.get(t, 0.0) for t, w in query.items()), i)
                for i, vec in enumerate(self.vectors)
            ),
            reverse=True,
        )

        best = scored[0][0] if scored else 0.0
        # Keep sentences that score close to the best one
        chosen = sorted(i for s, i in scored[:top_n] if s >= best * 0.6 and s > 0)
        return best, [self.sentences[i] for i in chosen]

    def keywords(self, n=10):
        counts = Counter(
            w.lower() for w in self.words
            if len(w) > 3 and w.lower() not in STOPWORDS and not w.isdigit()
        )
        return [w for w, _ in counts.most_common(n)]

    def summary(self, n=5):
        """Extractive summary: the sentences containing the most important words."""
        if len(self.sentences) <= n:
            return self.sentences

        weights = Counter(
            w.lower() for w in self.words
            if w.lower() not in STOPWORDS and len(w) > 2
        )
        top = max(weights.values()) if weights else 1

        def score(sentence):
            words = re.findall(r"[A-Za-z0-9']+", sentence.lower())
            if not words:
                return 0
            return sum(weights.get(w, 0) / top for w in words) / (len(words) ** 0.5)

        ranked = sorted(range(len(self.sentences)),
                        key=lambda i: score(self.sentences[i]), reverse=True)
        return [self.sentences[i] for i in sorted(ranked[:n])]

    def stats(self):
        parts = [f"**{len(self.words):,}** words", f"**{len(self.sentences):,}** sentences"]
        if self.pages:
            parts.insert(0, f"**{self.pages}** pages")
        if self.table:
            parts = [f"**{len(self.table) - 1:,}** rows", f"**{len(self.table[0])}** columns"]
        return ", ".join(parts)

    def overview(self):
        lines = [f"I read **{self.name}** ({self.stats()})."]

        if self.table:
            lines.append("**Columns:** " + ", ".join(self.table[0][:15]))
        else:
            lines.append("**Summary:**\n" + "\n".join(f"- {s}" for s in self.summary(4)))

        lines.append("**Keywords:** " + ", ".join(self.keywords(8)))
        lines.append("_Ask me anything about this file._")
        return "\n\n".join(lines)

    def answer(self, question):
        """Return (answer_markdown or None, relevance score 0..1)."""
        q = question.lower()

        if re.search(r"summar|tl;?dr|overview|what is (this|the) (file|document|pdf) about|main points", q):
            return "**Summary of " + self.name + ":**\n\n" + "\n".join(
                f"- {s}" for s in self.summary()), 1.0

        if re.search(r"keyword|main topics|key topics|important words", q):
            return "**Keywords:** " + ", ".join(self.keywords(15)), 1.0

        if re.search(r"how many (words|pages|sentences|rows|columns|lines)|how long|size of", q):
            return f"**{self.name}** has {self.stats()}.", 1.0

        if self.table and re.search(r"column|header|field", q):
            return "**Columns:** " + ", ".join(self.table[0]), 1.0

        score, sentences = self.search(question)

        # Require at least one real shared word, not just similar letters
        question_words = {t for t in _features(question) if t.startswith("w:")}
        shares_word = any(
            question_words & set(_features(s)) for s in sentences
        )

        if score < MIN_ANSWER_SCORE or not sentences or not shares_word:
            return None, 0.0

        return "\n\n".join(f"> {s}" for s in sentences), score
