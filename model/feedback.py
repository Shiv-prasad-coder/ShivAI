"""Save 👍/👎 ratings and suggested answers, and turn them into training data.

Feedback is kept in the database (the "feedback" table), so it survives
restarts and every replica sees it. Without a database (e.g. on the command
line with no DATABASE_URL) it falls back to feedback/feedback.jsonl.

Command line:
    python -m model.feedback            # summary of ratings
    python -m model.feedback --export   # write feedback/new_conversations.txt
then add the exported conversations to the knowledge base with:
    python merge_dataset.py feedback/new_conversations.txt
"""

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

FEEDBACK_FILE = Path("feedback/feedback.jsonl")
EXPORT_FILE = Path("feedback/new_conversations.txt")
_lock = threading.Lock()


def save(question, answer, source, rating, suggestion=None, db=None):
    """Save one rating ("up" or "down"), in the database if one is given."""
    record = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "question": question,
        "answer": answer,
        "source": source,
        "rating": rating,
    }
    if suggestion and suggestion.strip():
        record["suggestion"] = suggestion.strip()

    if db is not None:
        db.execute("INSERT INTO feedback (question, answer, source, rating, suggestion, created_at) "
                   "VALUES (?, ?, ?, ?, ?, ?)",
                   (question, answer or "", source, rating, record.get("suggestion"), record["time"]))
        return
    with _lock:
        FEEDBACK_FILE.parent.mkdir(exist_ok=True)
        with FEEDBACK_FILE.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")


def load(db=None):
    """All ratings, oldest first, from the database if one is given."""
    if db is not None:
        rows = db.query("SELECT question, answer, source, rating, suggestion, created_at "
                        "FROM feedback ORDER BY id")
        records = []
        for row in rows:
            record = {"time": row["created_at"], "question": row["question"],
                      "answer": row["answer"], "source": row["source"], "rating": row["rating"]}
            if row["suggestion"]:
                record["suggestion"] = row["suggestion"]
            records.append(record)
        return records
    if not FEEDBACK_FILE.exists():
        return []
    records = []
    for line in FEEDBACK_FILE.read_text(encoding="utf-8").splitlines():
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def to_jsonl(records):
    """Ratings as JSON lines (the admin panel's download)."""
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)


def import_file(db):
    """Move ratings from the old feedback file into the database (once).
    Returns how many were imported."""
    if not FEEDBACK_FILE.exists():
        return 0
    records = load()
    for record in records:
        if record.get("rating") in ("up", "down"):
            db.execute("INSERT INTO feedback (question, answer, source, rating, suggestion, created_at) "
                       "VALUES (?, ?, ?, ?, ?, ?)",
                       (record.get("question"), record.get("answer") or "", record.get("source"),
                        record["rating"], record.get("suggestion"),
                        record.get("time") or datetime.now(timezone.utc).isoformat(timespec="seconds")))
    # A new name each time, so a later import can't fail on (or overwrite) an
    # earlier one and leave the file to be imported again and again
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    number = 1
    while (target := FEEDBACK_FILE.with_name(f"feedback.imported-{stamp}-{number}.jsonl")).exists():
        number += 1
    FEEDBACK_FILE.rename(target)
    return len(records)


def latest_per_question(records):
    """If someone changed their rating, keep only their last one."""
    latest = {}
    for record in records:
        latest[(record.get("question"), record.get("answer"))] = record
    return list(latest.values())


def summary(records=None):
    records = latest_per_question(records if records is not None else load())
    up = sum(r["rating"] == "up" for r in records)
    down = sum(r["rating"] == "down" for r in records)
    suggestions = sum(bool(r.get("suggestion")) for r in records)
    return {"total": len(records), "up": up, "down": down, "suggestions": suggestions}


def _plain(markdown):
    """Strip markdown so an answer can go into the knowledge base."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", markdown)        # links
    text = re.sub(r"^\s*>\s?", "", text, flags=re.MULTILINE)       # quotes
    text = re.sub(r"_From the Wikipedia article on .*?_", "", text)
    text = re.sub(r"·?\s*_say \*\*tell me more\*\* to continue_", "", text)
    text = re.sub(r"Read the full article on Wikipedia", "", text)
    text = re.sub(r"[*_#`]", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def to_conversations(records=None, include_liked=True):
    """Knowledge-base entries from feedback, in the dataset format.

    - 👎 with a suggestion -> the suggested answer
    - 👍 on an answer that didn't come from the knowledge base (e.g. Wikipedia)
      -> that answer, so ShivAI knows it next time without the internet
    """
    entries = {}
    for record in latest_per_question(records if records is not None else load()):
        question = (record.get("question") or "").strip()
        if not question:
            continue
        if record["rating"] == "down" and record.get("suggestion"):
            entries[question.lower()] = (question, record["suggestion"])
        elif (include_liked and record["rating"] == "up"
              and record.get("source") in ("wikipedia", "dictionary")):
            answer = _plain(record.get("answer", ""))
            if answer:
                entries.setdefault(question.lower(), (question, answer))

    return "\n\n".join(
        f"<|user|>\n{q}\n<|assistant|>\n{a}\n<|end|>" for q, a in entries.values()
    ) + ("\n" if entries else "")


if __name__ == "__main__":
    import sys

    from model.database import get_database

    database = get_database()
    all_records = load(database)
    stats = summary(all_records)
    print(f"Ratings: {stats['total']}  (👍 {stats['up']}  👎 {stats['down']}, "
          f"{stats['suggestions']} with a suggested answer)")

    for record in latest_per_question(all_records):
        if record["rating"] == "down":
            print(f"\n👎 Q: {record['question']}\n   A: {record['answer'][:100]!r}")
            if record.get("suggestion"):
                print(f"   Suggested: {record['suggestion']}")

    if "--export" in sys.argv:
        EXPORT_FILE.parent.mkdir(exist_ok=True)
        EXPORT_FILE.write_text(to_conversations(all_records), encoding="utf-8")
        print(f"\nWrote {EXPORT_FILE}. Add it with: python merge_dataset.py {EXPORT_FILE}")
