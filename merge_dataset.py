"""Safely append ShivAI's add-on conversations to the existing dataset."""
from datetime import datetime
from pathlib import Path
import re
import sys

BASE = Path("dataset/formatted_conversations.txt")
ADDON = Path(
    sys.argv[1] if len(sys.argv) > 1 else "dataset/additional_conversations.txt"
)


def split_records(text: str) -> list[str]:
    return [part.strip() for part in text.split("<|end|>") if part.strip()]


def question_of(record: str) -> str:
    match = re.search(
        r"<\|user\|>\s*(.*?)\s*<\|assistant\|>",
        record,
        flags=re.DOTALL,
    )
    if not match:
        raise ValueError("A conversation is missing its user or assistant marker.")
    return re.sub(r"\s+", " ", match.group(1)).strip().casefold()


def main() -> int:
    if not BASE.is_file():
        print(f"ERROR: Could not find {BASE}. Run this script from the ShivAI project root.")
        return 1
    if not ADDON.is_file():
        print(f"ERROR: Could not find {ADDON}.")
        return 1

    original_text = BASE.read_text(encoding="utf-8")
    addon_text = ADDON.read_text(encoding="utf-8")
    original_records = split_records(original_text)
    addon_records = split_records(addon_text)

    known_questions = {question_of(record) for record in original_records}
    additions = []
    skipped = 0

    for record in addon_records:
        if "<|end|>" in record:
            raise ValueError("Unexpected end marker inside a split conversation block.")
        question = question_of(record)
        if not question or question in known_questions:
            skipped += 1
            continue
        known_questions.add(question)
        additions.append(record + "\n<|end|>")

    if not additions:
        print("No new conversations to add. Your dataset was not changed.")
        print(f"Existing conversations: {len(original_records)}")
        return 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = BASE.with_name(f"formatted_conversations_before_expansion_{stamp}.txt")
    backup.write_text(original_text, encoding="utf-8")

    separator = "\n\n" if original_text and not original_text.endswith("\n\n") else ""
    updated_text = original_text + separator + "\n\n".join(additions) + "\n"
    BASE.write_text(updated_text, encoding="utf-8")

    final_count = len(split_records(updated_text))
    print(f"Backup created: {backup}")
    print(f"Added conversations: {len(additions)}")
    print(f"Skipped duplicate/empty conversations: {skipped}")
    print(f"Total conversations now: {final_count}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}")
        raise SystemExit(1)
