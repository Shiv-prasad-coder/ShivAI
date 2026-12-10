"""Turn chat-speak into plain English before ShivAI answers.

normalize("how r u")       -> "how are you"
normalize("hik")           -> "hi"
normalize("heyyyy")        -> "hey"
normalize("wat is ur name")-> "what is your name"
normalize("kaise ho")      -> "how are you"
"""

import difflib
import re

# Whole messages (after cleanup) that mean something else
PHRASES = {
    # greetings and small talk
    "hru": "how are you", "hw r u": "how are you", "how r u": "how are you",
    "how ru": "how are you", "how r you": "how are you", "how are u": "how are you",
    "how r u doing": "how are you doing", "how u doing": "how are you doing",
    "hows it going": "how is it going", "how's it going": "how is it going",
    "wbu": "what about you", "hbu": "how about you", "n u": "and you", "and u": "and you",
    "wassup": "whats up", "wazzup": "whats up", "watsup": "whats up", "sup": "whats up",
    "wat up": "whats up", "what up": "whats up", "whatsup": "whats up",
    "gm": "good morning", "gud morning": "good morning", "gd morning": "good morning",
    "good mrng": "good morning", "gn": "good night", "gud night": "good night",
    "gd night": "good night", "ge": "good evening", "ga": "good afternoon",
    "ty": "thank you", "tysm": "thank you so much", "thx": "thanks", "thnx": "thanks",
    "thanx": "thanks", "tnx": "thanks", "tq": "thank you", "thank u": "thank you",
    "thanku": "thank you", "tku": "thank you",
    "bb": "bye", "bbye": "bye", "byee": "bye", "cya": "see you later", "c u": "see you later",
    "cu": "see you later", "see ya": "see you later", "ttyl": "talk to you later", "gtg": "i have to go",
    "g2g": "i have to go", "brb": "be right back", "see you": "see you later",
    "see u": "see you later", "see you soon": "see you later",
    "k": "ok", "kk": "ok", "okk": "ok", "okie": "ok", "okey": "ok", "okay": "ok",
    "ya": "yes", "yaa": "yes", "yup": "yes", "yep": "yes", "ye": "yes", "yea": "yes",
    "nah": "no", "nope": "no", "lol": "haha", "lmao": "haha", "rofl": "haha",
    "idk": "i don't know", "ikr": "i know right", "omg": "oh my god",
    "wyd": "what are you doing", "wru": "where are you", "ily": "i love you",
    "luv u": "i love you", "love u": "i love you",
    "who r u": "who are you", "who ru": "who are you", "wat r u": "what are you",
    "what r u": "what are you", "wat can u do": "what can you do",
    "what can u do": "what can you do", "wat is ur name": "what is your name",
    "whats ur name": "what is your name", "ur name": "what is your name",
    "ur name?": "what is your name",
    # Hinglish
    "kaise ho": "how are you", "kaise ho aap": "how are you", "aap kaise ho": "how are you",
    "kya haal hai": "how are you", "kya hal hai": "how are you", "kese ho": "how are you",
    "kaisa hai": "how are you", "kya chal raha hai": "whats up", "namaste": "hello",
    "namaskar": "hello", "shukriya": "thank you", "dhanyavad": "thank you",
    "dhanyawad": "thank you", "alvida": "goodbye", "theek hai": "ok", "thik hai": "ok",
    "haan": "yes", "nahi": "no", "tum kaun ho": "who are you", "aap kaun ho": "who are you",
    "tumhara naam kya hai": "what is your name", "aapka naam kya hai": "what is your name",
}

# Single words inside longer messages
WORDS = {
    "r": "are", "u": "you", "ur": "your", "urs": "yours", "y": "why", "wat": "what",
    "wht": "what", "wut": "what", "wats": "whats", "hw": "how", "wen": "when",
    "whn": "when", "wer": "where", "whr": "where", "wich": "which", "cn": "can",
    "cud": "could", "shud": "should", "wud": "would", "pls": "please", "plz": "please",
    "plzz": "please", "abt": "about", "bcoz": "because", "coz": "because", "cuz": "because",
    "bc": "because", "b4": "before", "2day": "today", "tmrw": "tomorrow", "tmr": "tomorrow",
    "2moro": "tomorrow", "2nite": "tonight", "gr8": "great", "nd": "and", "n": "and",
    "dat": "that", "dis": "this", "da": "the", "d": "the", "wid": "with", "w/": "with",
    "msg": "message", "ppl": "people", "smth": "something", "sth": "something",
    "sm1": "someone", "any1": "anyone", "ne1": "anyone", "every1": "everyone",
    "btw": "by the way", "imo": "in my opinion", "info": "information", "thru": "through",
    "tho": "though", "luv": "love", "gud": "good", "gd": "good", "bro": "friend",
    "im": "i am", "ive": "i have", "dont": "don't", "cant": "can't", "wont": "won't",
    "doesnt": "doesn't", "isnt": "isn't", "whats": "what is", "whos": "who is",
    "hows": "how is", "wheres": "where is", "thats": "that is", "lemme": "let me",
    "gimme": "give me", "wanna": "want to", "gonna": "going to", "gotta": "have to",
}

# Short forms that are also real words or symbols ("vitamin d", "300 bc",
# "the y axis", "what is r"). They are only expanded when the message is
# clearly chat-speak: another short form is in it, or the word sits where
# chat-speak puts it ("y is the sky blue", "where r you").
AMBIGUOUS = {"r", "y", "n", "d", "bc", "da", "nd"}
QUESTION_WORDS = {"how", "what", "who", "where", "when", "why", "which", "wat", "wht", "wut",
                  "hw", "wen", "wer", "whr"}
HELPING_VERBS = {"is", "are", "do", "does", "did", "not", "so", "would", "should", "can",
                 "cant", "can't", "dont", "don't", "u", "you", "r", "isnt", "isn't", "was", "were"}

GREETINGS = ["hi", "hey", "hello", "hola", "hiya", "heya", "yo"]
# Short real words that must not be "corrected" into a greeting
NOT_GREETINGS = {"his", "him", "hit", "hip", "her", "he", "hey", "hen", "hem", "yes",
                 "ho", "who", "how", "help", "hell", "held", "hold", "hole", "home",
                 "hope", "high", "hike", "hire", "hide", "hip", "jello", "cello", "yoga",
                 "you", "your", "toy", "boy", "joy", "hii"}


def _squeeze(word):
    """'hiiii' -> 'hi', 'heyyyy' -> 'hey', 'sooooo' -> 'so', but 'good' stays.
    Only letters are squeezed, so numbers like 1000 are never changed."""
    if re.search(r"([a-z])\1{2,}", word):
        once = re.sub(r"([a-z])\1+", r"\1", word)
        twice = re.sub(r"([a-z])\1{2,}", r"\1\1", word)
        for candidate in (once, twice):
            if candidate in GREETINGS or candidate in WORDS or candidate in PHRASES:
                return candidate
        return twice
    return word


def _greeting(word):
    """'hik' -> 'hi', 'helo' -> 'hello', 'hlo' -> 'hello', 'hii' -> 'hi'."""
    if word in GREETINGS:
        return word
    if word in ("hii", "hai", "hy", "hie", "hiee", "hlo", "hlw", "hloo", "helo", "hellow",
                "hallo", "hellu", "heloo", "hellooo", "hel", "heyy", "hayy", "hay"):
        return "hello" if word.startswith(("hl", "hel", "hal")) else (
            "hey" if word.startswith(("hey", "hay")) else "hi")
    if word in NOT_GREETINGS or len(word) > 6:
        return None
    close = difflib.get_close_matches(word, ["hi", "hey", "hello"], n=1, cutoff=0.66)
    return close[0] if close else None


def normalize(text):
    """Plain-English version of a chat message. Returns the original when
    nothing needs changing."""
    original = text
    cleaned = text.strip().lower()
    cleaned = re.sub(r"\s+", " ", cleaned)
    bare = cleaned.strip(" ?!.,;:)(\"'")

    words = [_squeeze(w) for w in re.findall(r"[a-z0-9/']+", bare)]
    if not words:
        return original

    joined = " ".join(words)
    if joined in PHRASES:
        return PHRASES[joined]

    # One or two short words that look like a greeting: "hik", "hlo", "hiii there"
    if len(words) <= 2:
        greeting = _greeting(words[0])
        if greeting and (len(words) == 1 or words[1] in ("there", "shivai", "bot", "friend",
                                                         "buddy", "bro", "all", "everyone")):
            return greeting if len(words) == 1 else f"{greeting} {words[1]}"

    chat_speak = any(w in WORDS and w not in AMBIGUOUS for w in words)
    expanded = [_expand(w, i, words, chat_speak) for i, w in enumerate(words)]
    if expanded == re.findall(r"[a-z0-9/']+", bare):
        return original  # nothing changed: keep the user's exact text

    joined = " ".join(expanded)
    if joined in PHRASES:
        return PHRASES[joined]
    # Swap the words in place so numbers, + - * / and other symbols are kept
    replacements = iter(expanded)
    result = re.sub(r"[a-z0-9/']+", lambda _: next(replacements), bare)
    return result + ("?" if cleaned.endswith("?") else "")


def _expand(word, index, words, chat_speak):
    if word not in WORDS:
        return word
    if word not in AMBIGUOUS or chat_speak:
        return WORDS[word]
    before = words[index - 1] if index else None
    after = words[index + 1] if index + 1 < len(words) else None
    if word == "y" and index == 0 and after in HELPING_VERBS:
        return WORDS[word]  # "y is the sky blue"
    if word == "r" and before in QUESTION_WORDS:
        return WORDS[word]  # "where r you"
    return word
