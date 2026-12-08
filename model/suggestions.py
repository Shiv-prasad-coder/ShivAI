"""Follow-up buttons shown under an answer ("When was he born?", "Show photos"...).

follow_ups(source, topic, description, question) -> [(label, prompt), ...]
The label is shown on the button; the prompt is sent as the next message.
"""

import re

PERSON = re.compile(
    r"\b(born|died|\d{4}\s*[–-]\s*\d{4}|actor|actress|singer|cricketer|footballer|player|"
    r"politician|president|prime minister|minister|scientist|engineer|physicist|chemist|"
    r"mathematician|writer|author|poet|novelist|businessman|businesswoman|entrepreneur|"
    r"director|film-?maker|musician|composer|artist|painter|philosopher|king|queen|emperor|"
    r"empress|athlete|chef|youtuber|founder|ceo|activist|leader|monarch|saint|journalist)\b",
    re.IGNORECASE,
)
PLACE = re.compile(
    r"\b(city|town|village|country|state|capital|river|mountain|lake|island|monument|"
    r"mausoleum|temple|church|mosque|palace|fort|tower|building|skyscraper|museum|park|"
    r"region|district|province|continent|ocean|sea|desert|bridge|stadium|waterfall|beach|"
    r"valley|volcano|national park|neighbourhood|neighborhood|area|landmark)\b",
    re.IGNORECASE,
)
ORGANISATION = re.compile(
    r"\b(company|corporation|team|club|franchise|organi[sz]ation|university|college|school|"
    r"band|party|agency|brand|startup|institute|association|federation|league|airline|bank)\b",
    re.IGNORECASE,
)


def kind_of(description):
    """'person', 'organisation', 'place' or 'thing', from a Wikipedia short description."""
    text = description or ""
    if PERSON.search(text) and not ORGANISATION.search(text):
        return "person"
    if ORGANISATION.search(text):
        return "organisation"
    if PLACE.search(text):
        return "place"
    return "thing"


def clean_name(title):
    """'Python (programming language)' -> ('Python', 'Python programming language')."""
    short = re.sub(r"\s*\(.*?\)\s*", " ", title or "").strip()
    full = re.sub(r"[()]", "", title or "").strip()
    return short, re.sub(r"\s+", " ", full)


def follow_ups(source, topic=None, description=None, question=""):
    if source == "file" or (source or "").startswith("file:"):
        return [("📝 Summarize", "Summarize"), ("🔑 Keywords", "What are the keywords?")]

    if not topic:
        return []
    short, full = clean_name(topic)
    if not short:
        return []

    if source == "wikipedia":
        kind = kind_of(description)
        first = {
            "person": ("🎂 When was {} born?", "When was {} born?"),
            "place": ("📍 Where is {}?", "Where is {}?"),
            "organisation": ("📅 When was {} founded?", "When was {} founded?"),
        }.get(kind)
        options = []
        if first:
            options.append((first[0].format(short), first[1].format(short)))
        options += [(f"🖼️ Photos of {short}", f"Show photos of {full}"),
                    ("📖 Tell me more", "Tell me more")]
    elif source == "web-images":
        options = [("🖼️ More photos", "More photos"),
                   (f"🌐 About {short}", f"Wikipedia {full}")]
    elif source == "dataset":
        options = [(f"🌐 {short} on Wikipedia", f"Wikipedia {full}"),
                   (f"🖼️ Photos of {short}", f"Show photos of {full}")]
    else:
        return []

    # Don't suggest the question that was just asked
    asked = re.sub(r"\W+", " ", question or "").strip().lower()
    return [(label, prompt) for label, prompt in options
            if re.sub(r"\W+", " ", prompt).strip().lower() != asked][:3]
