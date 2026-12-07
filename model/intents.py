"""Messages about what the user is going to send next.

"explain me the code which I will give you" -> ("code", reply asking them to paste it)
"can I send you a paragraph?"               -> ("text", ...)
"can I ask you something?"                  -> ("question", ...)
"""

import re

CODE_WORDS = (r"code|program|programme|script|snippet|function|class|query|sql|python|java|"
              r"javascript|html|css|c\+\+|bug|error|algorithm|logic|syntax")
TEXT_WORDS = (r"text|paragraph|para|essay|article|passage|story|poem|letter|email|mail|"
              r"document|doc|pdf|file|content|notes|info|information|data|report|resume|cv|message")

WILL_SEND = re.compile(
    r"\b(?:i\s+will|i'll|ill|i\s+am\s+going\s+to|i'm\s+going\s+to|im\s+going\s+to|i'm\s+gonna|"
    r"i\s+am\s+gonna|let\s+me|i\s+want\s+to|i\s+would\s+like\s+to|i'd\s+like\s+to|can\s+i|may\s+i|"
    r"should\s+i|shall\s+i|which\s+i(?:\s+will|'ll)?|that\s+i(?:\s+will|'ll)?|what\s+i(?:\s+will|'ll)?)\s+"
    r"(?:now\s+|just\s+|then\s+)?(?:give|send|share|paste|show|upload|post|provide|type|put|drop|attach|write)\b",
    re.IGNORECASE,
)
# Things a user sends (not concepts: "explain python" is a knowledge question)
SENT_THINGS = (r"code|program|programme|script|snippet|query|text|paragraph|para|essay|article|"
               r"passage|letter|email|document|doc|pdf|file|content|notes|report|resume|cv")
ASK_FOR_HELP = re.compile(
    rf"^(?:please\s+|pls\s+|can\s+you\s+|could\s+you\s+|will\s+you\s+|would\s+you\s+)?"
    rf"(?:explain|check|review|analy[sz]e|debug|fix|summari[sz]e|read|understand|correct|"
    rf"look\s+at|go\s+through|help\s+(?:me\s+)?(?:with|understand))\s+"
    rf"(?:me\s+)?(?:my|the|this|some|a|an|your|our)?\s*(?:\w+\s+)?(?:{SENT_THINGS})s?\s*\??$",
    re.IGNORECASE,
)
NEED_HELP = re.compile(
    rf"^(?:i\s+)?(?:need|want)\s+(?:your\s+)?help\s+(?:with|in|on|understanding)\s+"
    rf"(?:my|a|the|some|this)?\s*(?:\w+\s+)?(?:{SENT_THINGS})s?\s*\??$",
    re.IGNORECASE,
)
ASK_SOMETHING = re.compile(
    r"^(?:can|may|could)\s+i\s+ask\s+(?:you\s+)?(?:something|a\s+question|a\s+doubt|anything)\s*\??$"
    r"|^i\s+(?:have|got)\s+a\s+(?:question|doubt|query)\s*\??$",
    re.IGNORECASE,
)

REPLIES = {
    "code": ("Sure! 👍 Paste your code in your next message and I'll explain it step by step.\n\n"
             "I can walk through **Python** and **SQL** line by line, and summarize "
             "**JavaScript, Java, C/C++, C# and HTML**. You can also attach a code file with 📎."),
    "text": ("Sure! 👍 Paste the text in your next message, or attach a **PDF, Word or text file** "
             "with 📎. I'll summarize it, pick out the keywords, and answer your questions about it."),
    "question": "Of course! Go ahead and ask. 🙂",
}


def upcoming_content(message):
    """("code" | "text" | "question", reply) if the user is announcing what they
    will send, else None."""
    text = message.strip()
    lower = text.lower()

    if ASK_SOMETHING.match(lower):
        return "question", REPLIES["question"]

    announcing = bool(WILL_SEND.search(lower)) or bool(ASK_FOR_HELP.match(lower)) or bool(
        NEED_HELP.match(lower))
    if not announcing:
        return None

    if re.search(rf"\b(?:{CODE_WORDS})\b", lower):
        return "code", REPLIES["code"]
    if re.search(rf"\b(?:{TEXT_WORDS})\b", lower):
        return "text", REPLIES["text"]
    if WILL_SEND.search(lower) and len(lower.split()) <= 12:
        return "question", ("Sure, go ahead! 🙂 Send it in your next message: a question, "
                            "some code, text to summarize, or a file with 📎.")
    return None


def looks_like_long_text(message):
    """A pasted paragraph or article (not a question) worth summarizing."""
    text = message.strip()
    if len(text) < 280 or text.endswith("?"):
        return False
    sentences = re.findall(r"[^.!?\n]{20,}[.!?]", text)
    return len(sentences) >= 3
