"""Checks that chat-speak gets proper answers.

Run:  python test_normalize.py
"""

from model.normalize import normalize

# message -> expected normalized text
EXPECTED = {
    "how r u": "how are you", "hru": "how are you", "How R U?": "how are you",
    "how are u": "how are you", "hw r u": "how are you", "how r u doing": "how are you doing",
    "hik": "hi", "hii": "hi", "hiiiii": "hi", "hiii there": "hi there", "hie": "hi",
    "hlo": "hello", "helo": "hello", "hellooo": "hello", "hlw": "hello", "heyyy": "hey",
    "heyy": "hey", "hey there": "hey there", "Hi!": "hi", "yo": "yo",
    "gm": "good morning", "gn": "good night", "gud morning": "good morning",
    "thx": "thanks", "ty": "thank you", "tysm": "thank you so much", "thank u": "thank you",
    "bbye": "bye", "cya": "see you later", "ttyl": "talk to you later", "gtg": "i have to go",
    "wassup": "whats up", "sup": "whats up", "wbu": "what about you",
    "k": "ok", "kk": "ok", "okie": "ok", "yup": "yes", "nope": "no", "idk": "i don't know",
    "who r u": "who are you", "wat is ur name": "what is your name",
    "whats ur name": "what is your name", "what can u do": "what can you do",
    "wat is python": "what is python", "wht is ai": "what is ai",
    "y is the sky blue": "why is the sky blue", "cn u help me": "can you help me",
    "tell me abt java plz": "tell me about java please", "who r u?": "who are you",
    "kaise ho": "how are you", "kya haal hai": "how are you", "namaste": "hello",
    "shukriya": "thank you", "tum kaun ho": "who are you",
    "where r you": "where are you", "u know 5+3": "you know 5+3",
    "wat is 1000 usd in inr": "what is 1000 usd in inr",
}

# These must stay exactly as typed
UNCHANGED = [
    "what is python", "who is apj abdul kalam", "his photos", "help", "how", "who",
    "his", "home", "yes", "hello", "hi", "show me taj mahal photos", "what is 25*4",
    "good morning", "define serendipity", "Hike", "Explain recursion",
    # numbers and letters that are not chat-speak
    "convert 1000 usd to inr", "10000 km to miles", "what is 1000 + 2000",
    "what is vitamin d", "what is r", "300 bc history", "y axis meaning", "n queens problem",
]


def main():
    failures = 0
    for message, expected in EXPECTED.items():
        got = normalize(message).rstrip("?")
        if got != expected:
            failures += 1
            print(f"FAIL {message!r}: got {got!r}, want {expected!r}")
    for message in UNCHANGED:
        got = normalize(message)
        if got.lower() != message.lower():
            failures += 1
            print(f"FAIL unchanged {message!r}: got {got!r}")
    total = len(EXPECTED) + len(UNCHANGED)
    print(f"\n{total - failures}/{total} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)
