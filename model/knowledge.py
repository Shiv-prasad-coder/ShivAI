"""Learn from questions ShivAI couldn't answer.

- log_question(): remember a question that got "I don't know", a weak match,
  or a 👎 (only the question text is stored, not who asked it)
- top_unanswered(): the most-asked open questions, for the admin panel
- add_answer(): add a question/answer to the knowledge base (stored in the
  database, so it survives restarts of the live site) and close matching questions
- retriever(): a search index over the added answers, checked before the dataset
"""

import re
import threading

from model.database import now_iso
from model.retrieval import Retriever

REASONS = ("unknown", "partial", "thumbs_down")
MAX_QUESTION_LENGTH = 300
MAX_ANSWER_LENGTH = 4000

_cache = {"version": None, "retriever": None}
_cache_lock = threading.Lock()


class KnowledgeError(ValueError):
    pass


def normalize_question(question):
    """'What is   Python??' -> 'what is python' (to group the same question)."""
    text = re.sub(r"[^\w\s']", " ", (question or "").lower())
    return re.sub(r"\s+", " ", text).strip()


def log_question(db, question, reason):
    """Record a question that wasn't answered well. Returns True if stored."""
    if reason not in REASONS:
        raise ValueError(f"Unknown reason: {reason}")
    question = " ".join((question or "").split())[:MAX_QUESTION_LENGTH]
    normalized = normalize_question(question)
    if len(normalized) < 2:
        return False
    db.execute("INSERT INTO question_log (question, normalized, reason, created_at) "
               "VALUES (?, ?, ?, ?)", (question, normalized, reason, now_iso()))
    return True


def top_unanswered(db, limit=15):
    """Open questions, most-asked first: [{normalized, question, count, reasons, last_asked}]."""
    rows = db.query(
        "SELECT normalized, COUNT(*) AS count, MAX(created_at) AS last_asked, MAX(id) AS last_id "
        "FROM question_log WHERE resolved = 0 GROUP BY normalized "
        "ORDER BY count DESC, last_id DESC LIMIT ?", (limit,))
    result = []
    for row in rows:
        detail = db.query("SELECT question, reason FROM question_log WHERE normalized = ? "
                          "AND resolved = 0 ORDER BY id DESC", (row["normalized"],))
        result.append({
            "normalized": row["normalized"],
            "question": detail[0]["question"],
            "count": row["count"],
            "reasons": sorted({d["reason"] for d in detail}),
            "last_asked": row["last_asked"],
        })
    return result


def dismiss(db, normalized):
    """Close a question without answering it (e.g. spam)."""
    db.execute("UPDATE question_log SET resolved = 1 WHERE normalized = ?", (normalized,))


def add_answer(db, question, answer, added_by=None):
    """Add a question/answer to the knowledge base and close matching questions."""
    question = " ".join((question or "").split())
    answer = (answer or "").strip()
    if len(normalize_question(question)) < 2:
        raise KnowledgeError("Please enter the question.")
    if not answer:
        raise KnowledgeError("Please write an answer.")
    if len(question) > MAX_QUESTION_LENGTH or len(answer) > MAX_ANSWER_LENGTH:
        raise KnowledgeError("That question or answer is too long.")

    normalized = normalize_question(question)
    existing = db.query_one("SELECT id FROM knowledge WHERE LOWER(question) = ?", (question.lower(),))
    if existing:
        db.execute("UPDATE knowledge SET answer = ?, added_by = ?, created_at = ? WHERE id = ?",
                   (answer, added_by, now_iso(), existing["id"]))
        entry_id = existing["id"]
    else:
        entry_id = db.execute("INSERT INTO knowledge (question, answer, added_by, created_at) "
                              "VALUES (?, ?, ?, ?)", (question, answer, added_by, now_iso()))
    db.execute("UPDATE question_log SET resolved = 1 WHERE normalized = ?", (normalized,))
    return entry_id


def list_answers(db):
    return db.query("SELECT id, question, answer, added_by, created_at FROM knowledge ORDER BY id DESC")


def delete_answer(db, entry_id):
    db.execute("DELETE FROM knowledge WHERE id = ?", (entry_id,))


def retriever(db):
    """Search index over the added answers (rebuilt only when they change), or None."""
    version = db.query_one("SELECT COUNT(*) AS n, MAX(id) AS last, MAX(created_at) AS changed "
                           "FROM knowledge")
    key = (id(db), version["n"], version["last"], version["changed"])
    with _cache_lock:
        if _cache["version"] != key:
            pairs = [(r["question"], r["answer"]) for r in db.query("SELECT question, answer FROM knowledge")]
            _cache["retriever"] = Retriever(pairs=pairs) if pairs else None
            _cache["version"] = key
        return _cache["retriever"]


def find_answer(db, question, threshold=0.75):
    """(answer, matched_question) from the added answers, or None."""
    index = retriever(db)
    if index is None:
        return None
    results = index.search(question)
    if not results:
        return None
    score, matched, answer = results[0]
    if score >= threshold and index.shares_word(question, matched):
        return answer, matched
    return None
