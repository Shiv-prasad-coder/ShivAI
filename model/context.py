"""Conversation memory: understand follow-up questions.

After "Who is APJ Abdul Kalam?", the question "When was he born?" becomes
"When was A. P. J. Abdul Kalam born?" and is answered from his article.
"""

import re
from model.cache import remember

from model import web
from model.documents import Document

PRONOUN = re.compile(r"\b(he|she|him|her|hers|his|they|them|their|theirs|it|its)\b", re.IGNORECASE)
POSSESSIVE = {"his", "its", "their", "theirs", "hers"}

# Sentences where "it" doesn't refer to anything ("is it raining", "what time is it")
DUMMY_IT = re.compile(
    r"\bit(?:'s| is| was)? (?:raining|snowing|sunny|cloudy|hot|cold|windy|time|true|possible|"
    r"okay|ok|fine|late|early|good|bad|necessary|important|worth)\b|\b(?:what time|is it)\s*$"
    r"|\bhow (?:is|was) it going\b|\bi (?:like|love|hate|get|got) it\b",
    re.IGNORECASE,
)
FILE_WORDS = re.compile(r"\b(image|picture|photo|pic|file|document|pdf|doc|upload|uploaded|attachment)\b",
                        re.IGNORECASE)

# Questions whose subject is worth remembering when answered from the knowledge base
TOPIC_QUESTION = re.compile(
    r"^(?:what|who) (?:is|are|was|were)\b|^(?:explain|define|describe|tell me about)\b", re.IGNORECASE)


def remember_from_question(question):
    """Topic to remember after a knowledge-base answer, or None."""
    if not TOPIC_QUESTION.match(question.strip()):
        return None
    topic = web.topic_of(question)
    return topic if 0 < len(topic.split()) <= 5 else None


def resolve(question, entity, files_present=False):
    """Replace pronouns with the remembered entity. Returns the question unchanged
    when there is nothing to resolve."""
    if not entity or not PRONOUN.search(question):
        return question
    if DUMMY_IT.search(question):
        return question
    if files_present and FILE_WORDS.search(question):
        return question  # "is it a photo?", "what's in it" -> about the uploaded file

    def replace(match):
        word = match.group(1).lower()
        following = question[match.end():].lstrip()
        # "her" before a noun is possessive ("her husband"), otherwise an object ("about her")
        if word in POSSESSIVE or (word == "her" and following[:1].isalpha()
                                  and not re.match(r"(and|or|but|to|in|on|at|for)\b", following)):
            return f"{entity}'s"
        return entity

    return PRONOUN.sub(replace, question)


@remember(maxsize=32)
def _article_document(title):
    paragraphs = web.article_paragraphs(title)
    if not paragraphs:
        return None
    try:
        return Document(f"{title}.txt", "\n".join(paragraphs).encode("utf-8"))
    except ValueError:
        return None


def answer_from_article(title, question):
    """Answer a follow-up from the remembered Wikipedia article.

    Returns markdown quoting the most relevant sentences, or None.
    """
    document = _article_document(title)
    if document is None:
        return None

    # The article is about the entity, so its name doesn't help find the answer
    name_words = set(re.findall(r"[a-z]+", title.lower()))
    wanted = [w for w in re.findall(r"[a-z0-9]+", question.lower())
              if w not in name_words and w not in QUESTION_STOPWORDS and len(w) >= 3]
    if not wanted and re.match(r"\s*where\b", question.lower()):
        # "Where is the Taj Mahal?": the intro usually says where ("... in Agra, India")
        for sentence in document.sentences[:8]:
            if re.search(r"\b(?:in|at|near)\s+(?:the\s+)?[A-Z][a-z]+(?:,\s+[A-Z][a-z]+)?", sentence):
                return f"> {sentence}"
        return None
    if not wanted:
        return None

    q = question.lower()
    wants_place = bool(re.match(r"\s*where\b", q))
    wants_date = not wants_place and (
        bool(re.match(r"\s*(when|what year|which year|what date)\b", q)) or " born" in f" {q}")
    wants_person = bool(re.match(r"\s*who\b", q))
    wants_number = bool(re.match(r"\s*how (many|much|tall|big|long|old|high|far)\b", q))

    # Score = share of question words found (with stems and synonyms), plus a bonus
    # when the sentence has the kind of answer asked for. Earlier sentences win
    # ties, since the intro holds the key facts.
    best_score, best_index, best_coverage = 0.0, None, 0.0
    for index, sentence in enumerate(document.sentences):
        words = re.findall(r"[a-z0-9]+", sentence.lower())
        matched = sum(any(_matches(w, s) for s in words) for w in wanted)
        coverage = matched / len(wanted)
        if coverage == 0:
            continue

        score = coverage
        if wants_date and re.search(r"\b1[0-9]{3}\b|\b20[0-9]{2}\b", sentence):
            score += 0.3
        if wants_person and re.search(r"(?<!^)(?<![.!?] )\b[A-Z][a-z]+ [A-Z][a-z]+", sentence):
            score += 0.2
        if wants_number and re.search(r"\d", sentence):
            score += 0.3
        if wants_place and re.search(r"\b(?:in|at|near|from) (?:the )?[A-Z][a-z]+", sentence):
            score += 0.3

        if score > best_score:
            best_score, best_index, best_coverage = score, index, coverage

    if best_index is None or best_coverage < 0.5 or (len(wanted) >= 3 and best_coverage < 0.67):
        return None

    return f"> {document.sentences[best_index]}"


QUESTION_STOPWORDS = {
    "what", "when", "where", "which", "who", "whom", "whose", "why", "how", "did", "does",
    "was", "were", "are", "the", "and", "for", "with", "about", "tell", "know", "his", "her",
    "its", "their", "him", "them", "she", "they", "you", "your", "many", "much", "any", "get",
    "got", "has", "have", "had", "this", "that", "there", "from", "into", "can", "could",
}


SYNONYMS = {
    "built": {"constructed", "construction", "commissioned", "built", "build", "erected"},
    "build": {"constructed", "construction", "commissioned", "built", "erected"},
    "created": {"created", "designed", "developed", "conceived", "invented", "founded", "creator"},
    "create": {"created", "designed", "developed", "conceived", "invented", "founded", "creator"},
    "invented": {"invented", "created", "developed", "inventor", "devised"},
    "founded": {"founded", "established", "founder", "co-founded", "started"},
    "born": {"born", "birth"},
    "die": {"died", "death", "passed"},
    "died": {"died", "death", "passed"},
    "made": {"made", "built", "constructed", "composed"},
    "study": {"studied", "graduated", "educated", "attended", "degree"},
    "married": {"married", "wife", "husband", "spouse"},
    "work": {"worked", "career", "employed", "joined"},
    "released": {"released", "launched", "published", "debuted"},
    "located": {"located", "situated", "lies"},
    "live": {"lived", "lives", "resided", "resides"},
}


def _matches(question_word, sentence_word):
    synonyms = SYNONYMS.get(question_word)
    if synonyms and sentence_word in synonyms:
        return True
    return _same_word(question_word, sentence_word)


def _same_word(a, b):
    """'die'~'died', 'award'~'awards', 'study'~'studied'."""
    if a == b:
        return True
    shorter, longer = sorted((a, b), key=len)
    if len(shorter) >= 3 and longer.startswith(shorter) and len(longer) - len(shorter) <= 3:
        return True
    return len(a) >= 5 and len(b) >= 5 and a[:4] == b[:4]
