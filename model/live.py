"""Live information from free services that need no API key.

- Currency rates: Frankfurter (European Central Bank reference rates)
- News headlines: Google News RSS
- Time in other cities: Open-Meteo geocoding (for the timezone) + zoneinfo

Each *_request() function recognises a question; each answer function returns
markdown, or None if the service is unavailable.
"""

import re
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from model.cache import remember
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

from model.web import HEADERS, TIMEOUT, _get

# ---------------------------------------------------------------- currency --

CURRENCY_WORDS = {
    "usd": "USD", "dollar": "USD", "dollars": "USD", "us dollar": "USD", "us dollars": "USD", "$": "USD",
    "inr": "INR", "rupee": "INR", "rupees": "INR", "rs": "INR", "₹": "INR", "indian rupee": "INR",
    "indian rupees": "INR",
    "eur": "EUR", "euro": "EUR", "euros": "EUR", "€": "EUR",
    "gbp": "GBP", "pound": "GBP", "pounds": "GBP", "pound sterling": "GBP", "£": "GBP",
    "jpy": "JPY", "yen": "JPY", "japanese yen": "JPY",
    "cny": "CNY", "yuan": "CNY", "rmb": "CNY", "renminbi": "CNY",
    "aud": "AUD", "australian dollar": "AUD", "australian dollars": "AUD",
    "cad": "CAD", "canadian dollar": "CAD", "canadian dollars": "CAD",
    "sgd": "SGD", "singapore dollar": "SGD", "singapore dollars": "SGD",
    "chf": "CHF", "swiss franc": "CHF", "swiss francs": "CHF", "franc": "CHF", "francs": "CHF",
    "hkd": "HKD", "hong kong dollar": "HKD", "nzd": "NZD", "krw": "KRW", "won": "KRW",
    "thb": "THB", "baht": "THB", "myr": "MYR", "ringgit": "MYR", "zar": "ZAR", "rand": "ZAR",
    "sek": "SEK", "nok": "NOK", "dkk": "DKK", "brl": "BRL", "real": "BRL", "mxn": "MXN",
    "peso": "MXN", "idr": "IDR", "rupiah": "IDR", "php": "PHP", "try": "TRY", "lira": "TRY",
    "pln": "PLN", "zloty": "PLN", "huf": "HUF", "czk": "CZK", "ils": "ILS", "shekel": "ILS",
    "aed": "AED", "dirham": "AED", "dirhams": "AED", "sar": "SAR", "riyal": "SAR",
}
DEFAULT_TO = "INR"

CONVERT = re.compile(
    r"^(?:please\s+)?(?:convert|change|exchange|how much is|how much are|what is|what's|whats)?\s*"
    r"(?P<amount>\d[\d,]*(?:\.\d+)?)?\s*(?P<from>[a-z$€£₹][a-z ]*?|[$€£₹])\s*"
    r"(?:to|in|into|=|vs|versus|against)\s+(?P<to>[a-z$€£₹][a-z ]*?)"
    r"(?:\s+(?:rate|rates|today|now|currently|price))*$",
    re.IGNORECASE,
)
RATE_ONLY = re.compile(
    r"^(?:what is |what's |whats |today'?s |current |the )*(?P<from>[a-z][a-z ]*?)\s+"
    r"(?:rate|exchange rate|price|value)(?:\s+(?:today|now|in india))?$",
    re.IGNORECASE,
)


def _currency(word):
    word = (word or "").strip().lower()
    word = re.sub(r"^(?:the|a|an)\s+", "", word)
    return CURRENCY_WORDS.get(word) or (word.upper() if re.fullmatch(r"[a-z]{3}", word)
                                         and word.upper() in CURRENCY_WORDS.values() else None)


def currency_request(question):
    """(amount, from_code, to_code) or None."""
    text = question.strip().rstrip("?!. ").replace("rs.", "rs").lower()
    text = re.sub(r"(\d)\s*(k)\b", lambda m: m.group(1) + "000", text)  # "5k usd"
    text = re.sub(r"([$€£₹])\s*(\d[\d,]*(?:\.\d+)?)", r"\2 \1", text)   # "$100" -> "100 $"
    match = CONVERT.match(text)
    if match:
        source, target = _currency(match.group("from")), _currency(match.group("to"))
        if source and target and source != target:
            amount = float((match.group("amount") or "1").replace(",", ""))
            return amount, source, target
    match = RATE_ONLY.match(text)
    if match:
        source = _currency(match.group("from"))
        if source and source != DEFAULT_TO:
            return 1.0, source, DEFAULT_TO
    return None


@remember(maxsize=1)
def _supported():
    data = _get("https://api.frankfurter.app/currencies")
    return set(data) if isinstance(data, dict) else None


def convert(amount, source, target):
    supported = _supported()
    if supported is not None:
        missing = [c for c in (source, target) if c not in supported]
        if missing:
            return (f"Sorry, I don't have rates for **{', '.join(missing)}**. I can convert between "
                    f"{len(supported)} major currencies, like USD, EUR, GBP, JPY and INR.")
    data = _get("https://api.frankfurter.app/latest", amount=amount, **{"from": source}, to=target)
    if not data or target not in data.get("rates", {}):
        return None
    result = data["rates"][target]
    rate = result / amount if amount else 0
    return (f"### 💱 {amount:,.2f} {source} = {result:,.2f} {target}\n\n"
            f"1 {source} = {rate:,.4f} {target}  \n"
            f"_European Central Bank reference rate for {data.get('date', 'today')}. "
            "Banks and apps add their own fees._")


# -------------------------------------------------------------------- news --

NEWS = re.compile(
    # "what's the news" yes; "what is news" (a definition question) no
    r"^(?:please\s+)?(?:show me |tell me |get me |give me |any |what(?:'s| is| are) the )?(?:the )?"
    r"(?:latest |today'?s |top |recent |breaking |current |new |daily )*(?:news|headlines)"
    r"(?:\s+(?:today|now|please))?"
    r"(?:\s+(?:about|on|for|in|from|regarding|of)\s+(?P<topic>.+?))?(?:\s+(?:today|now|please))?$",
    re.IGNORECASE,
)
TOPIC_NEWS = re.compile(
    r"^(?:show me |tell me |get me |give me |any )?(?:the )?(?:latest |today'?s |top |recent |breaking )*"
    r"(?P<topic>[a-z0-9][a-z0-9 .&'-]{1,40}?)\s+(?:news|headlines)(?:\s+(?:today|now|please))?$",
    re.IGNORECASE,
)
NOT_NEWS_TOPICS = {"fake", "good", "bad", "the", "what", "is", "any", "some", "more"}


def news_request(question):
    """Topic string ("" for top headlines), or None if this isn't a news request."""
    text = question.strip().rstrip("?!. ")
    match = NEWS.match(text)
    if match:
        return (match.group("topic") or "").strip()
    match = TOPIC_NEWS.match(text)
    if match:
        topic = match.group("topic").strip()
        first = topic.split()[0].lower()
        if topic.lower() not in NOT_NEWS_TOPICS and first not in (
                "what", "who", "whats", "what's", "how", "why", "is", "are", "where", "when", "which"):
            return topic
    return None


def _time_ago(published, now):
    seconds = (now - published).total_seconds()
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} d ago"


def news(topic="", count=6, now=None):
    import os
    if os.environ.get("SHIVAI_OFFLINE"):
        return None
    params = {"hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
    url = "https://news.google.com/rss"
    if topic:
        url += "/search"
        params["q"] = topic
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
    except (requests.RequestException, ElementTree.ParseError):
        return None
    return format_news(root, topic, count, now)


def format_news(root, topic, count=6, now=None):
    now = now or datetime.now(timezone.utc)
    lines = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        source = (item.findtext("source") or "").strip()
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3]
        when = ""
        try:
            when = _time_ago(parsedate_to_datetime(item.findtext("pubDate")), now)
        except (TypeError, ValueError):
            pass
        title = title.replace("[", "(").replace("]", ")")
        details = " · ".join(p for p in (source, when) if p)
        lines.append(f"{len(lines) + 1}. [{title}]({link})" + (f"  \n   _{details}_" if details else ""))
        if len(lines) == count:
            break
    if not lines:
        return f"I couldn't find any recent news about **{topic}**." if topic else None
    heading = f"### 📰 Latest news about {topic}" if topic else "### 📰 Top headlines"
    return heading + "\n\n" + "\n".join(lines) + "\n\n_Headlines from Google News._"


# -------------------------------------------------------------- world time --

WORLD_TIME = re.compile(
    r"^(?:what(?:'s| is) the |what )?(?:current |local |exact )?(?:time|date and time)\s+"
    r"(?:is it\s+|now\s+|right now\s+)?(?:in|at|for)\s+(?P<place>[a-z][a-z .'-]{1,40})$"
    r"|^what time is it (?:now |right now )?(?:in|at)\s+(?P<place2>[a-z][a-z .'-]{1,40})$"
    r"|^(?P<place3>[a-z][a-z .'-]{1,40}?)\s+(?:local\s+)?time(?:\s+now)?$",
    re.IGNORECASE,
)
NOT_PLACES = {"what", "the", "current", "local", "real", "screen", "run", "free", "my", "your",
              "this", "dinner", "lunch", "bed", "prime", "quality", "half", "full", "part",
              "spare", "over", "next", "last", "same", "it", "a", "any", "some", "exact"}


def world_time_request(question):
    match = WORLD_TIME.match(question.strip().rstrip("?!. "))
    if not match:
        return None
    place = (match.group("place") or match.group("place2") or match.group("place3") or "").strip()
    place = re.sub(r"\s+(?:now|right now|today)$", "", place, flags=re.IGNORECASE)
    if not place or place.lower() in NOT_PLACES or place.split()[0].lower() in NOT_PLACES:
        return None
    return place


def world_time(place, now=None):
    data = _get("https://geocoding-api.open-meteo.com/v1/search", name=place, count=1)
    if not data or not data.get("results"):
        return None
    spot = data["results"][0]
    try:
        zone = ZoneInfo(spot["timezone"])
    except (KeyError, ZoneInfoNotFoundError):
        return None
    local = (now or datetime.now(timezone.utc)).astimezone(zone)
    where = ", ".join(p for p in (spot.get("name"), spot.get("admin1"), spot.get("country")) if p)
    offset = local.utcoffset()
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    utc = f"UTC{sign}{abs(minutes) // 60}" + (f":{abs(minutes) % 60:02d}" if minutes % 60 else "")
    return (f"### 🕒 {local.strftime('%I:%M %p').lstrip('0')} in {where}\n\n"
            f"{local.strftime('%A, %d %B %Y')} · {utc} ({spot['timezone']})")
