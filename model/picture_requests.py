"""Understand the many ways people ask for pictures.

parse("show me 3 HD photos of the Taj Mahal please")
    -> PictureRequest(topic="taj mahal", count=3, generate=False)

Covered (see test_picture_requests.py for 100+ examples):
  noun first     photos of X, HD wallpapers of X, a picture showing X
  topic first    X photos, X pics please, X wallpaper hd, X photo gallery
  bare           photos: X, image X
  polite/asking  can you show me..., do you have any pictures of..., is there a photo of...
  wanting        I want to see X, let me see X, show me X, I'd like pictures of X
  appearance     what does X look like, how does X look, show me what X looks like
  quantity       show me 3 photos of X, a few pictures of X
  generation     draw a cat, generate an image of X, create a picture of X
  search verbs   google X images, image search X, search for pictures of X
  typos/slang    picutres, pix, fotos, imgs, gimme, lemme see, pls, plz
  Hinglish       taj mahal ki photo dikhao, photo dikhao taj mahal
Follow-ups ("more photos", "show me more") are handled by is_more_request().
"""

import re
from dataclasses import dataclass

DEFAULT_COUNT = 6
MAX_COUNT = 12

NOUN = (
    r"(?:pictures?|pics?|pix|pictur|images?|imgs?|photos?|fotos?|photographs?|"
    r"snaps?|snapshots?|wallpapers?|backgrounds?|visuals?|illustrations?|drawings?|"
    r"paintings?|artworks?|gifs?|clip ?arts?|stock photos?|selfies?|"
    r"picutres?|pictues?|pitures?|picures?|phots?|photoes|imges?|imgaes?|imagess?)"
)

# Opening words that only signal a request: "please can you show me some ..."
POLITE = (
    r"(?:(?:hey|hi|ok|okay|so|yo)\s+(?:shivai\s*)?,?\s*)?"
    r"(?:(?:please|pls|plz|kindly|can you|can u|could you|could u|would you|will you|"
    r"would you mind|i want you to|i'd like you to|i would like you to|"
    r"is it possible to|are you able to)\s+)*"
)
VERB = (
    r"(?:show(?:\s+me)?|find(?:\s+me)?|get(?:\s+me)?|give(?:\s+me)?|gimme|display|"
    r"search(?:\s+for)?|search up|look up|look for|send(?:\s+me)?|fetch(?:\s+me)?|"
    r"pull up|bring up|bring me|load|provide(?:\s+me)?|share|post|drop|grab(?:\s+me)?|"
    r"google|bing|lemme see|let me see|let me have|"
    r"i(?: want| wanna| would like|'d like|d like| need| wish) to see|i wanna see|"
    r"i(?: want| wanna| need| would like|'d like|d like)|"
    r"(?:can|could|may) i (?:see|have|get)|"
    r"do you have|have you got|you got|got|are there|is there|any)"
)
QUANTITY = (
    r"(?:(?P<count>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
    r"|(?:a few|few|several|some|any|a couple of|couple of|couple|a bunch of|lots of|many|"
    r"more|a|an|the|me)\s+)*"
)
QUALITY = (
    r"(?:(?:hd|full hd|4k|8k|uhd|high[- ]?quality|high[- ]?res(?:olution)?|hq|good|nice|"
    r"beautiful|cool|amazing|awesome|best|real|actual|random|free|latest|recent|famous|"
    r"stunning|great|clear)\s+)*"
)
GENERATE = r"(?:generate|create|make|draw|paint|design|render|produce|sketch|imagine)"

NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
           "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}

PATTERNS = [
    # "draw a cat", "generate an image of a dragon"
    ("generate", rf"^{GENERATE}\s+(?:me\s+)?{QUANTITY}{QUALITY}(?:{NOUN}\s+(?:of|showing|with|for)\s+)?(?P<topic>.+)$"),
    # "show me photos of X", "do you have any HD pictures of X"
    ("search", rf"^(?:{VERB}\s+)?{QUANTITY}{QUALITY}{NOUN}\s+(?:of|for|about|on|showing|with|from|related to)\s+(?P<topic>.+)$"),
    # "google X images", "image search X", "search images of X"
    ("search", rf"^(?:google|bing)\s+(?:images?\s+(?:of|for)\s+)?(?P<topic>.+?)(?:\s+{NOUN})?$"),
    ("search", rf"^(?:image|picture|photo)\s+search\s+(?:for\s+)?(?P<topic>.+)$"),
    # Hinglish: "taj mahal ki photo dikhao", "photo dikhao taj mahal"
    ("search", rf"^(?P<topic>.+?)\s+(?:ki|ka|ke|ki koi|ka koi)\s+{NOUN}(?:\s+(?:dikhao|dikha do|dikhaiye|bhejo|bhej do|chahiye|do|dikhana))?$"),
    ("search", rf"^{NOUN}\s+(?:dikhao|dikha do|bhejo)\s+(?P<topic>.+)$"),
    # appearance: "what does a tiger look like", "how does mars look"
    ("search", r"^(?:show me |tell me )?what (?:does|do|did) (?P<topic>.+?) (?:look|looks|looked)(?: like)?$"),
    ("search", r"^how (?:does|do|did) (?P<topic>.+?) look(?: like)?$"),
    ("search", r"^(?:show me |let me see |i want to see )?what (?P<topic>.+?) (?:looks|look) like$"),
    # topic first: "taj mahal photos", "show me some cute cat pictures"
    ("search", rf"^(?:{VERB}\s+)?{QUANTITY}{QUALITY}(?P<topic>.+?)\s+{QUALITY}{NOUN}(?:\s+(?:gallery|collection))?$"),
    # bare: "photos: taj mahal", "image taj mahal"
    ("search", rf"^{QUALITY}{NOUN}\s*[:\-]?\s+(?P<topic>.+)$"),
    # no picture word: "show me the eiffel tower", "I want to see a red panda"
    ("search", r"^(?:show me|let me see|lemme see|i want to see|i wanna see|i'd like to see|"
               r"i would like to see|can i see|could i see)\s+(?P<topic>.+)$"),
]
COMPILED = [(kind, re.compile(pattern, re.IGNORECASE)) for kind, pattern in PATTERNS]

TRAILING = re.compile(
    r"(?:\s+(?:please|pls|plz|now|right now|for me|online|on the internet|from the internet|"
    r"from internet|from google|from the web|in hd|in 4k|in high quality|hd|4k|"
    r"if you can|if possible|thanks|thank you|thx|real quick|asap))+$",
    re.IGNORECASE,
)
LEADING = re.compile(r"^(?:(?:of|me|some|any|an?|the|few|a few|more)\s+)+", re.IGNORECASE)

# Topics that show the sentence is not a picture search
NOT_A_TOPIC = re.compile(
    r"^(?:what|how|why|when|where|which|who|whom|whose|is|are|was|were|do|does|did|can|"
    r"could|should|would|will|i|we|you|he|she|they|it|there|to)\b"
    r"|\b(?:my|your|our|his|her|their|this|these|those|that|it|uploaded|attached|above)$"
    r"|\b(?:my|your|our|this|these|those|uploaded|attached)\b"
    r"|\b(?:compress|resize|edit|upload|convert|delete|crop|save|rotate|format|process|"
    r"processing|compression|blur|filter|optimi[sz]e|enhance|scan|print|take|taking|took|"
    r"store|storing|backup|recover)\w*\b"
    r"|\b(?:define|definition|meaning|explain|describe|description|"
    r"code|example|examples|difference|differences|steps|way|ways|answer|result|"
    r"solution|joke|jokes|menu|options|settings|error|errors|output|weather|time|date|"
    r"file|files|document|summary|list|table|chart|graph|plot|diagram in|not|n't|"
    r"problem|issue|working|broken|size|resolution|dimensions?|width|height|quality|"
    r"metadata|exif|pixels?|colou?rs? (?:in|of) (?:the|this))\b"
    r"|\b(?:for|to|with|in|of|on|and|from|by|at|or)$",
    re.IGNORECASE,
)

MORE_REQUEST = re.compile(
    rf"^(?:{POLITE})(?:show(?:\s+me)?|give(?:\s+me)?|send(?:\s+me)?|get(?:\s+me)?|any|some|i want|need)?\s*"
    rf"(?:(?:\d{{1,2}}|a few)\s+)?(?:more|other|another|different|next|new)\s+(?:(?:\d{{1,2}})\s+)?(?:ones?|{NOUN})"
    rf"(?:\s+(?:please|pls|plz))?$"
    rf"|^(?:next page|load more|more like (?:this|these)|show more {NOUN})$",
    re.IGNORECASE,
)


@dataclass
class PictureRequest:
    topic: str
    count: int = DEFAULT_COUNT
    generate: bool = False


def _clean(text):
    text = text.strip().lower()
    text = re.sub(r"[“”\"`]|(?<!\w)'|'(?!\w)", "", text)   # quotes, but keep "i'd"
    text = re.sub(r"\s+", " ", text)
    return text.rstrip(" ?!.,;:")


def _clean_topic(topic):
    topic = TRAILING.sub("", topic.strip(" ,:-"))
    topic = LEADING.sub("", topic)
    topic = re.sub(r"\s+", " ", topic).strip(" ,:-")
    return topic


def parse(question):
    """Return a PictureRequest, or None if the sentence isn't asking for pictures
    of a named topic (see bare_request() for "show pictures also")."""
    if bare_request(question) is not None:
        return None
    text = _clean(question)
    text = re.sub(rf"^{POLITE}", "", text).strip()
    text = TRAILING.sub("", text).strip()   # "... photos please", "... wallpaper hd"

    for kind, pattern in COMPILED:
        match = pattern.match(text)
        if not match:
            continue

        topic = _clean_topic(match.group("topic"))
        words = topic.split()

        if (not topic or len(topic) < 2 or len(words) > 8 or NOT_A_TOPIC.search(topic)
                or FILLER_ONLY.match(topic)):
            continue

        # "draw"/"sketch" alone are clear; "make/create/design X" needs a picture word
        if kind == "generate" and not re.search(NOUN, text) and not re.match(
                r"^(?:draw|paint|sketch|imagine)\b", text):
            continue

        count = DEFAULT_COUNT
        if "count" in pattern.groupindex and match.group("count"):
            value = match.group("count")
            count = int(value) if value.isdigit() else NUMBERS.get(value, DEFAULT_COUNT)
        elif kind != "generate" and re.search(r"\b(?:a|an|one)\s+(?:\w+\s+)?(?:picture|pic|image|photo|photograph|"
                       r"wallpaper|drawing|painting|selfie|snap)\b(?!s)", text):
            count = 3   # "a photo of X" -> a few options, not a whole grid
        count = max(1, min(count, MAX_COUNT))

        return PictureRequest(topic=topic, count=count, generate=(kind == "generate"))

    return None


FILLER_ONLY = re.compile(
    r"^(?:(?:also|too|again|please|now|then|as well|aswell|as|well|more|it|him|her|them|"
    r"this|that|this one|that one|the same|same|those|these|one|ones)\s*)+$",
    re.IGNORECASE,
)
BARE_REQUEST = re.compile(
    rf"^(?:(?:also|and|now|then|ok|okay|so)\s+)?(?:(?:{VERB})\s+)?{QUANTITY}{QUALITY}{NOUN}"
    r"(?:\s+(?:of|for|about)\s+(?:it|him|her|them|this|that|this one|that one|the same|"
    r"those|these|same|the team|the place|the person))?"
    r"(?:\s+(?:too|also|as well|aswell|please|again|now|then))*$",
    re.IGNORECASE,
)


def bare_request(question):
    """Picture request without its own topic ("show pictures also", "any pics?",
    "photos of it too"). Returns the number of pictures wanted, or None.
    The caller uses the current conversation topic."""
    if is_more_request(question):
        return None  # "more photos" continues the previous search
    text = re.sub(rf"^{POLITE}", "", _clean(question)).strip()
    text = TRAILING.sub("", text).strip()
    match = BARE_REQUEST.match(text)
    if not match:
        return None
    value = match.group("count")
    if value:
        count = int(value) if value.isdigit() else NUMBERS.get(value, DEFAULT_COUNT)
        return max(1, min(count, MAX_COUNT))
    return DEFAULT_COUNT


def is_more_request(question):
    """'more photos', 'show me more', 'another one' -> True."""
    return bool(MORE_REQUEST.match(_clean(question)))
