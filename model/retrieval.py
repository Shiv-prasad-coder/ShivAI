"""Retrieval-based answers: find the most similar dataset question (TF-IDF).

Pure Python, no extra dependencies. Uses word tokens plus character
trigrams so small typos ("pyhton") still match.
"""

import difflib
import math
import re
from collections import Counter

DATASET_PATH = "dataset/formatted_conversations.txt"

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "to", "of", "in",
    "on", "for", "and", "or", "do", "does", "did", "can", "you", "me",
    "please", "tell", "about", "i", "my", "it", "this", "that",
    "what", "whats", "how", "why", "who", "when", "where", "which",
    "explain", "define", "describe", "mean", "means", "s",
}


ABBREVIATIONS = {
    "ai": "artificial intelligence", "ml": "machine learning", "dl": "deep learning",
    "nlp": "natural language processing", "os": "operating system", "db": "database",
    "dbms": "database management system", "oop": "object oriented programming",
    "js": "javascript", "ui": "user interface", "ux": "user experience",
    "cpu": "cpu", "llm": "large language model",
}


def _features(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    content = [w for w in words if w not in STOPWORDS] or words

    features = Counter(f"w:{w}" for w in content)

    for word in content:
        padded = f"#{word}#"
        for i in range(len(padded) - 2):
            features[f"c:{padded[i:i + 3]}"] += 0.5

    return features


class Retriever:
    def __init__(self, path=DATASET_PATH, pairs=None):
        """Index the dataset file, or a given list of (question, answer) pairs."""
        self.pairs = []

        if pairs is not None:
            self.pairs = [(q.strip(), a.strip()) for q, a in pairs if q.strip() and a.strip()]
        else:
            with open(path, "r", encoding="utf-8") as file:
                text = file.read()

            for block in text.split("<|end|>"):
                if "<|user|>" not in block or "<|assistant|>" not in block:
                    continue

                user_part, answer = block.split("<|assistant|>", 1)
                question = user_part.split("<|user|>", 1)[1].strip()
                answer = answer.strip()

                if question and answer:
                    self.pairs.append((question, answer))

        document_features = [_features(q) for q, _ in self.pairs]

        document_frequency = Counter()
        for features in document_features:
            document_frequency.update(features.keys())

        total = len(self.pairs)
        self.idf = {
            term: math.log((1 + total) / (1 + count)) + 1
            for term, count in document_frequency.items()
        }

        # Words never seen in the dataset count as "rare": they lower the
        # match score instead of being silently ignored.
        self.unknown_idf = math.log(1 + total) + 1

        self.known_words = sorted({
            term[2:] for term in self.idf if term.startswith("w:")
        })

        self.vectors = [self._vectorize(f) for f in document_features]

    def _vectorize(self, features):
        vector = {
            term: count * self.idf.get(term, self.unknown_idf)
            for term, count in features.items()
        }
        norm = math.sqrt(sum(v * v for v in vector.values())) or 1.0
        return {term: v / norm for term, v in vector.items()}

    def shares_word(self, question, other):
        """True if both texts contain at least one common meaningful word."""
        def words(text):
            return {w for w in re.findall(r"[a-z0-9]+", self._correct_spelling(text))
                    if w not in STOPWORDS and len(w) >= 2}
        return bool(words(question) & words(other))

    def _correct_spelling(self, question):
        """Replace unknown words with the closest dataset word (pyhton -> python),
        and expand abbreviations (AI -> artificial intelligence)."""
        corrected = []
        text = question.lower()

        # Not in questions about ShivAI itself: "are you an AI?"
        if not re.search(r"\b(you|your|yourself)\b", text):
            for short, full in ABBREVIATIONS.items():
                text = re.sub(rf"\b{short}\b", full, text)

        for word in re.findall(r"[a-z0-9]+", text):
            if word in STOPWORDS or f"w:{word}" in self.idf or len(word) < 4:
                corrected.append(word)
                continue

            close = difflib.get_close_matches(
                word, self.known_words, n=3, cutoff=0.8
            )
            # Only real words of similar length ("pyhton" -> "python"),
            # never things like "asdf" -> "0xasdf"
            close = [c for c in close if c.isalpha() and abs(len(c) - len(word)) <= 1]
            corrected.append(close[0] if close else word)

        return " ".join(corrected)

    def search(self, question, top_n=1):
        """Return [(score, dataset_question, answer), ...], best first."""
        query = self._vectorize(_features(self._correct_spelling(question)))

        scored = []
        for (q, a), vector in zip(self.pairs, self.vectors):
            score = sum(w * vector.get(term, 0.0) for term, w in query.items())
            scored.append((score, q, a))

        scored.sort(key=lambda item: item[0], reverse=True)
        return scored[:top_n]


if __name__ == "__main__":
    retriever = Retriever()
    print("Indexed", len(retriever.pairs), "question/answer pairs")

    for q in [
        "what is pyhton",
        "Explain connection pooling",
        "who are you",
        "what's the weather on mars",
    ]:
        score, match, answer = retriever.search(q)[0]
        print(f"\n{q!r}\n  score={score:.2f}  match={match!r}\n  -> {answer[:100]}")
