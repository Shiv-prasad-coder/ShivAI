"""Internet features using free public services that need no API key.

- Wikipedia: answers and pictures for general-knowledge questions
- Wikimedia Commons: image search
- Open-Meteo: current weather
- Free Dictionary API: word definitions

Every function returns None when offline or when nothing relevant is found,
so the chatbot keeps working without internet.
"""

import html
import os
import re
from functools import lru_cache

import requests

HEADERS = {"User-Agent": "ShivAI-chatbot/1.0 (educational project)"}
TIMEOUT = 8

FILLER = re.compile(
    r"^(please |can you |could you |hey |ok |so )*"
    r"(tell me (about|who|what)|tell me|who (is|was|are|were)|what (is|are|was|were)( an?| the)?|"
    r"where (is|are)|when (is|was|did)|explain|define|describe|search( wikipedia)?( for)?|"
    r"do you know( about)?|information (on|about)|info (on|about)|give me info( on| about)?)\s+",
    re.IGNORECASE,
)
STOP = {"the", "a", "an", "of", "in", "on", "is", "are", "was", "for", "to", "and",
        "who", "what", "about", "me", "tell", "does", "do", "how", "why", "which",
        "also", "too", "please", "pls", "plz", "again", "some", "any", "more", "show",
        "give", "get", "can", "you", "i", "want", "know", "now", "just"}


def _get(url, **params):
    if os.environ.get("SHIVAI_OFFLINE"):  # tests: never depend on live websites
        return None
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError):
        return None


def _content_words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 1}


def _strip_tags(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def topic_of(question):
    """'Who is APJ Abdul Kalam?' -> 'APJ Abdul Kalam'"""
    topic = question.strip().rstrip("?!. ")
    previous = None
    while previous != topic:
        previous, topic = topic, FILLER.sub("", topic)
    topic = topic.strip() or question.strip()

    for short, full in ABBREVIATIONS.items():
        topic = re.sub(rf"\b{short}\b", full, topic, flags=re.IGNORECASE)
    return topic


ABBREVIATIONS = {
    "usa": "United States", "us": "United States", "uk": "United Kingdom",
    "uae": "United Arab Emirates", "pm": "Prime Minister", "ww2": "World War II",
    "ww1": "World War I",
}


# ------------------------------------------------------------- Wikipedia --

def _clean_extract(text):
    """Drop pronunciation leftovers: 'Kalam (  UB-duul kə-LAHM; 15 October' -> 'Kalam (15 October'."""
    text = re.sub(r"\(\s+[^();]*;\s*", "(", text)
    return re.sub(r"\s*\(\s*\)", "", text)


def _stem(words):
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words}


QUESTION_FORM = re.compile(
    r"^(?:what|who|whom|whose|where|when|why|how|which|is|are|was|were|do|does|did|can|"
    r"could|tell me|explain|define|describe|search|info|information|history of|facts about)\b",
    re.IGNORECASE,
)


def worth_looking_up(question):
    """False for fragments and typos ("df\\", "ok k", "xyz") that would match
    a random article. A lookup needs a real question, a topic of 2+ words,
    or a single word of 4+ letters ("Einstein")."""
    text = question.strip().lower()
    words = re.findall(r"[a-z0-9]+", text)
    if not words:
        return False

    # Initials ("A. P. J. Abdul Kalam", "J.K. Rowling") aren't typos: leave them out
    topic = re.sub(r"\b[a-z]\.", " ", topic_of(question).lower())
    content = [w for w in re.findall(r"[a-z0-9]+", topic) if w not in STOP]
    if QUESTION_FORM.match(text):
        return any(len(w) >= 2 for w in content)
    if len(content) >= 2:
        return all(len(w) >= 2 for w in content) and sum(len(w) >= 3 for w in content) >= 1
    return len(content) == 1 and len(content[0]) >= 4 and not content[0].isdigit()


@lru_cache(maxsize=256)
def wikipedia(question):
    """Return {title, text, image, url} for the best-matching article, or None.

    One API request fetches search results with their intros and pictures.
    """
    if not worth_looking_up(question):
        return None

    topic = topic_of(question)
    article = _wikipedia_lookup(topic)
    if article:
        return article

    # Nothing relevant: maybe a typo ("mumubai indians"). Ask Wikipedia's
    # "did you mean" and try once more with its suggestion.
    suggestion = _wikipedia_suggestion(topic)
    if suggestion and suggestion.lower() != topic.lower():
        article = _wikipedia_lookup(suggestion)
        if article:
            article["corrected"] = suggestion
            return article
    return None


def _wikipedia_suggestion(topic):
    data = _get("https://en.wikipedia.org/w/api.php", action="query", format="json",
                list="search", srsearch=topic, srlimit=1, srinfo="suggestion", srprop="")
    return ((data or {}).get("query", {}).get("searchinfo", {}) or {}).get("suggestion")


def _wikipedia_lookup(topic):
    data = _get("https://en.wikipedia.org/w/api.php", action="query", format="json",
                generator="search", gsrsearch=topic, gsrlimit=3, redirects=1,
                prop="extracts|pageimages|pageprops|info|description", exintro=1, explaintext=1,
                exlimit=3, piprop="thumbnail", pithumbsize=400, ppprop="disambiguation",
                inprop="url")
    if not data or "query" not in data:
        return None

    wanted = _stem(_content_words(topic))
    pages = sorted(data["query"]["pages"].values(), key=lambda page: page.get("index", 99))

    for page in pages:
        text = (page.get("extract") or "").strip()
        if not text or "disambiguation" in page.get("pageprops", {}):
            continue

        # Relevance: most of the question's words must appear in the title or intro
        found = _stem(_content_words(page["title"]) | _content_words(text[:800]))
        if len(wanted & found) / max(len(wanted), 1) < 0.6:
            continue

        text = _clean_extract(text)
        paragraphs = [p for p in text.split("\n") if p.strip()]
        return {
            "title": page["title"],
            "text": "\n\n".join(paragraphs[:2]),
            "image": page.get("thumbnail", {}).get("source"),
            "description": page.get("description", ""),
            "url": page.get("fullurl", f"https://en.wikipedia.org/wiki/{page['title'].replace(' ', '_')}"),
        }

    return None


@lru_cache(maxsize=64)
def _article_paragraphs(title):
    data = _get("https://en.wikipedia.org/w/api.php", action="query", prop="extracts",
                explaintext=1, exsectionformat="plain", titles=title, redirects=1,
                format="json")
    if not data or "query" not in data:
        return []

    page = next(iter(data["query"].get("pages", {}).values()), {})

    # Keep real paragraphs; drop headings and stop at the reference sections
    paragraphs = []
    for line in _clean_extract(page.get("extract", "")).split("\n"):
        line = line.strip()
        if line.lower() in END_SECTIONS:
            break
        if len(line) > 80:
            paragraphs.append(line)
    return paragraphs


END_SECTIONS = {
    "see also", "references", "notes", "bibliography", "further reading", "external links",
    "works", "books", "publications", "selected works", "filmography", "discography",
    "sources", "citations", "footnotes", "literary works", "writings",
}


def article_paragraphs(title):
    """All paragraphs of a Wikipedia article (cached)."""
    return _article_paragraphs(title)


def wikipedia_more(title, start, count=3):
    """Paragraphs [start, start+count) of an article (for 'tell me more').

    Returns (text, next_start) or (None, start) when there is nothing more.
    """
    paragraphs = _article_paragraphs(title)[start:start + count]
    if not paragraphs:
        return None, start
    return "\n\n".join(paragraphs), start + len(paragraphs)


# ---------------------------------------------------------- Image search --

def image_request(question):
    """PictureRequest(topic, count, generate) or None. See model/picture_requests.py."""
    from model.picture_requests import parse
    return parse(question)


@lru_cache(maxsize=128)
def search_images(query, count=6, page=1):
    """Openly licensed images: [{thumb, page, title, credit}].

    Openverse first (built for this, 100 requests/min anonymously),
    Wikimedia Commons as a fallback.
    """
    return _openverse_images(query, count, page) or _commons_images(query, count, page)


def _openverse_images(query, count, page=1):
    data = _get("https://api.openverse.org/v1/images/", q=query, page_size=count,
                page=page, mature="false")
    images = []

    for item in (data or {}).get("results", []):
        license_name = f"CC {item.get('license', '').upper()} {item.get('license_version', '')}".strip()
        if item.get("license") in ("cc0", "pdm"):
            license_name = "Public domain"
        images.append({
            "thumb": item.get("thumbnail") or item.get("url"),
            "page": item.get("foreign_landing_url") or item.get("url"),
            "title": (item.get("title") or query)[:70],
            "credit": " / ".join(p for p in ((item.get("creator") or "")[:50], license_name) if p),
        })

    return images


def _commons_images(query, count, page=1):
    data = _get("https://commons.wikimedia.org/w/api.php", action="query", format="json",
                generator="search", gsrsearch=f"{query} filetype:bitmap", gsrnamespace=6,
                gsrlimit=count, gsroffset=(page - 1) * count, prop="imageinfo", iiprop="url|extmetadata",
                iiurlwidth=500, iiextmetadatafilter="Artist|LicenseShortName")
    if not data:
        return []

    pages = sorted(data.get("query", {}).get("pages", {}).values(),
                   key=lambda page: page.get("index", 0))
    images = []

    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        if not info.get("thumburl"):
            continue
        meta = info.get("extmetadata", {})
        artist = _strip_tags(meta.get("Artist", {}).get("value", ""))[:50]
        license_name = meta.get("LicenseShortName", {}).get("value", "")
        images.append({
            "thumb": info["thumburl"],
            "page": info.get("descriptionurl"),
            "title": re.sub(r"^File:|\.\w+$", "", page.get("title", ""))[:70],
            "credit": " / ".join(p for p in (artist, license_name) if p),
        })

    return images


# --------------------------------------------------------------- Weather --

# Whole words only ("train for mumbai" and "brain of a human" are not weather).
# Hot/cold/rain count only as "is it raining in…", "how hot is it in…", so
# "how to treat a cold in children" is not a weather question. "Climate of
# India" is left to Wikipedia: it is about the climate, not today's weather.
WEATHER_REQUEST = re.compile(
    r"(?:\b(?:weather|temperature|forecast)\b(?:\s+like|\s+today|\s+now|\s+tomorrow)?"
    r"\s+(?:in|at|for|of)"
    r"|\b(?:is|will)\s+it\s+(?:be\s+)?(?:rain(?:ing)?|hot|cold|sunny|snow(?:ing)?)"
    r"(?:\s+today|\s+now|\s+tomorrow)?\s+(?:in|at)"
    r"|\bhow\s+(?:hot|cold)\s+is\s+it(?:\s+today|\s+now)?\s+(?:in|at))"
    r"\s+([a-z .'-]+)",
    re.IGNORECASE,
)
WEATHER_CODES = {
    0: ("☀️", "clear sky"), 1: ("🌤️", "mainly clear"), 2: ("⛅", "partly cloudy"),
    3: ("☁️", "overcast"), 45: ("🌫️", "fog"), 48: ("🌫️", "freezing fog"),
    51: ("🌦️", "light drizzle"), 53: ("🌦️", "drizzle"), 55: ("🌧️", "heavy drizzle"),
    61: ("🌦️", "light rain"), 63: ("🌧️", "rain"), 65: ("🌧️", "heavy rain"),
    71: ("🌨️", "light snow"), 73: ("🌨️", "snow"), 75: ("❄️", "heavy snow"),
    80: ("🌦️", "rain showers"), 81: ("🌧️", "heavy showers"), 82: ("⛈️", "violent showers"),
    95: ("⛈️", "thunderstorm"), 96: ("⛈️", "thunderstorm with hail"), 99: ("⛈️", "severe thunderstorm"),
}


def weather_request(question):
    match = WEATHER_REQUEST.search(question.strip().rstrip("?!. "))
    if not match:
        return None
    place = re.sub(r"\s+(today|now|right now|tomorrow)$", "", match.group(1).strip(), flags=re.I)
    return place or None


def weather(place):
    """Current weather as markdown, or None."""
    geo = _get("https://geocoding-api.open-meteo.com/v1/search", name=place, count=1)
    if not geo or not geo.get("results"):
        return None
    spot = geo["results"][0]

    data = _get("https://api.open-meteo.com/v1/forecast",
                latitude=spot["latitude"], longitude=spot["longitude"], timezone="auto",
                current="temperature_2m,apparent_temperature,relative_humidity_2m,"
                        "wind_speed_10m,weather_code",
                daily="temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                forecast_days=1)
    if not data or "current" not in data:
        return None

    now, today = data["current"], data.get("daily", {})
    icon, label = WEATHER_CODES.get(now.get("weather_code"), ("🌡️", "unknown conditions"))
    where = ", ".join(p for p in (spot.get("name"), spot.get("admin1"), spot.get("country")) if p)

    lines = [
        f"### {icon} {round(now['temperature_2m']) + 0}°C in {where}",
        f"**{label.capitalize()}**, feels like {round(now['apparent_temperature']) + 0}°C",
        f"💧 Humidity {now['relative_humidity_2m']}%  ·  💨 Wind {now['wind_speed_10m']:.0f} km/h",
    ]
    if today.get("temperature_2m_max"):
        lines.append(
            f"📅 Today: high {round(today['temperature_2m_max'][0]) + 0}°C, "
            f"low {round(today['temperature_2m_min'][0]) + 0}°C, "
            f"{today['precipitation_probability_max'][0]}% chance of rain")
    return "\n\n".join(lines)


# ------------------------------------------------------------ Dictionary --

DEFINE_REQUEST = re.compile(
    r"^(?:define|definition of|meaning of|what is the meaning of|what does)\s+"
    r"(?:the word\s+)?[\"']?([a-z-]+)[\"']?(?:\s+mean)?$",
    re.IGNORECASE,
)


def define_request(question):
    match = DEFINE_REQUEST.match(question.strip().rstrip("?!. "))
    return match.group(1).lower() if match else None


@lru_cache(maxsize=256)
def define(word):
    data = _get(f"https://api.dictionaryapi.dev/api/v2/entries/en/{requests.utils.quote(word)}")
    if not isinstance(data, list) or not data:
        return None

    entry = data[0]
    phonetic = entry.get("phonetic") or next(
        (p.get("text") for p in entry.get("phonetics", []) if p.get("text")), "")
    lines = [f"### 📖 {entry.get('word', word)}" + (f"  `{phonetic}`" if phonetic else "")]

    for meaning in entry.get("meanings", [])[:3]:
        lines.append(f"**{meaning.get('partOfSpeech', '')}**")
        for item in meaning.get("definitions", [])[:2]:
            line = f"- {item.get('definition', '')}"
            if item.get("example"):
                line += f"\n  _e.g. \"{item['example']}\"_"
            lines.append(line)
        synonyms = meaning.get("synonyms", [])[:5]
        if synonyms:
            lines.append(f"  Synonyms: {', '.join(synonyms)}")

    return "\n\n".join(lines)
