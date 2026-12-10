"""ShivAI chat app.  Run with:  python -m streamlit run app.py"""

import hmac
import html
import json
import os
import re
import threading
import time
from datetime import datetime

import streamlit as st

from model.documents import DOCUMENT_EXTENSIONS, MIN_ANSWER_SCORE, Document, extension
from model.generate import respond, retriever
from model.images import IMAGE_EXTENSIONS, ImageInfo
from model.skills import skill_answer
from model import web
from model.picture_requests import bare_request, is_more_request
from model.context import answer_from_article, remember_from_question, resolve
from model import feedback, speech
from model.normalize import normalize
from model.code_explainer import explain as explain_code, extract_code
from model.intents import looks_like_long_text, upcoming_content
from account_ui import database, database_failed, render_account_sidebar, render_chat_list, reset_chat, save_message
from model import knowledge, live, llm, stackoverflow
from model.suggestions import clean_name, follow_ups

st.set_page_config(page_title="ShivAI", page_icon="🤖", layout="centered")

# ---------------------------------------------------------------- styling --

st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;800&display=swap');

html, body, [class*="css"], .stMarkdown, .stChatInput textarea {
    font-family: 'Inter', sans-serif;
}
/* Hide Streamlit's menu and toolbar actions, but keep the sidebar arrows */
#MainMenu, footer, [data-testid="stMainMenu"], [data-testid="stToolbarActions"] {
    visibility: hidden;
}
[data-testid="stHeader"] { background: transparent; }
[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"] {
    visibility: visible !important;
}
[data-testid="stExpandSidebarButton"] {
    background: linear-gradient(135deg, #8B5CF6, #06B6D4); color: #fff;
    border-radius: 12px; box-shadow: 0 4px 18px rgba(139, 92, 246, .45);
}

.stApp {
    background:
        radial-gradient(1200px 600px at 10% -10%, rgba(139, 92, 246, .18), transparent 60%),
        radial-gradient(900px 500px at 110% 10%, rgba(6, 182, 212, .14), transparent 60%),
        #0B0F1A;
}

/* ----- hero ----- */
.hero { text-align: center; padding: 2.2rem 0 1.2rem; }
.hero .logo {
    width: 74px; height: 74px; margin: 0 auto 14px; border-radius: 22px;
    display: grid; place-items: center; font-size: 38px;
    background: linear-gradient(135deg, #8B5CF6, #06B6D4);
    box-shadow: 0 10px 40px rgba(139, 92, 246, .45);
    animation: float 4s ease-in-out infinite;
}
@keyframes float { 50% { transform: translateY(-6px); } }
.hero h1 {
    font-size: 3rem; font-weight: 800; margin: 0; letter-spacing: -1px;
    background: linear-gradient(90deg, #C4B5FD, #67E8F9, #C4B5FD);
    background-size: 200% auto; -webkit-background-clip: text; background-clip: text;
    -webkit-text-fill-color: transparent; animation: shine 6s linear infinite;
}
@keyframes shine { to { background-position: 200% center; } }
.hero p { color: #9AA3B8; margin-top: .4rem; font-size: 1.05rem; }

/* ----- feature cards ----- */
.cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 1.2rem 0 1.6rem; }
.card {
    background: rgba(255, 255, 255, .04); border: 1px solid rgba(255, 255, 255, .08);
    border-radius: 16px; padding: 14px 16px; transition: .2s;
}
.card:hover { border-color: rgba(139, 92, 246, .6); transform: translateY(-2px); }
.card b { display: block; margin: 4px 0 2px; color: #E6E8F0; }
.card span { color: #9AA3B8; font-size: .85rem; }
@media (max-width: 640px) { .cards { grid-template-columns: 1fr; } }

/* ----- chat ----- */
[data-testid="stChatMessage"] {
    background: rgba(255, 255, 255, .03); border: 1px solid rgba(255, 255, 255, .06);
    border-radius: 18px; padding: .9rem 1rem; margin-bottom: .6rem;
    animation: fadein .35s ease;
}
@keyframes fadein { from { opacity: 0; transform: translateY(6px); } }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
    background: linear-gradient(135deg, rgba(139, 92, 246, .16), rgba(6, 182, 212, .10));
    border-color: rgba(139, 92, 246, .25);
}
.stChatMessage blockquote {
    border-left: 3px solid #8B5CF6; background: rgba(139, 92, 246, .08);
    padding: .4rem .8rem; border-radius: 0 10px 10px 0; color: #D7DAE5;
}

.badge {
    display: inline-block; margin-top: 6px; padding: 2px 10px; border-radius: 999px;
    font-size: .75rem; font-weight: 600; letter-spacing: .2px;
}
.b-dataset { background: rgba(16, 185, 129, .15); color: #6EE7B7; }
.b-partial { background: rgba(245, 158, 11, .15); color: #FCD34D; }
.b-unknown { background: rgba(148, 163, 184, .15); color: #CBD5E1; }
.b-skill   { background: rgba(6, 182, 212, .15); color: #67E8F9; }
.b-file    { background: rgba(139, 92, 246, .18); color: #C4B5FD; }
.b-web     { background: rgba(59, 130, 246, .16); color: #93C5FD; }

/* web image results */
.img-credit { font-size: .74rem; color: #9AA3B8; margin: -6px 0 10px; line-height: 1.3; }
.img-credit a { color: #C4B5FD; text-decoration: none; }
[data-testid="stChatMessage"] img { border-radius: 12px; }

.chip {
    display: inline-block; margin: 0 6px 6px 0; padding: 4px 10px; border-radius: 10px;
    background: rgba(255, 255, 255, .06); border: 1px solid rgba(255, 255, 255, .1);
    font-size: .82rem;
}

/* suggestion buttons */
div[data-testid="stHorizontalBlock"] .stButton button {
    width: 100%; border-radius: 14px; border: 1px solid rgba(255, 255, 255, .1);
    background: rgba(255, 255, 255, .04); color: #D7DAE5; padding: .7rem; transition: .2s;
}
div[data-testid="stHorizontalBlock"] .stButton button:hover {
    border-color: #8B5CF6; color: #fff; background: rgba(139, 92, 246, .12);
}

/* sidebar */
[data-testid="stSidebar"] { background: rgba(20, 26, 43, .85); border-right: 1px solid rgba(255,255,255,.06); }
.side-brand { font-size: 1.4rem; font-weight: 800; margin-bottom: .2rem; }
.side-brand span {
    background: linear-gradient(90deg, #C4B5FD, #67E8F9);
    -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent;
}
[data-testid="stMetricValue"] { font-size: 1.4rem; }
</style>
""",
    unsafe_allow_html=True,
)

BADGES = {
    "dataset": ("b-dataset", "📚 Knowledge base"),
    "dataset-partial": ("b-partial", "🤔 Closest match"),
    "unknown": ("b-unknown", "❓ Not in my knowledge"),
    "skill": ("b-skill", "🧮 Calculated"),
    "image": ("b-file", "🖼️ Image analysis"),
    "wikipedia": ("b-web", "🌐 Wikipedia"),
    "web-images": ("b-web", "🖼️ Openverse / Wikimedia Commons"),
    "weather": ("b-web", "🌦️ Open-Meteo"),
    "dictionary": ("b-web", "📖 Free Dictionary"),
    "code": ("b-skill", "💻 Code explainer"),
    "currency": ("b-web", "💱 Frankfurter · ECB rates"),
    "news": ("b-web", "📰 Google News"),
    "stackoverflow": ("b-web", "💻 Stack Overflow"),
    "ai": ("b-partial", "🤖 AI-generated · may be wrong"),
    "world-time": ("b-skill", "🕒 World clock"),
}
CODE_FILE_LANGUAGES = {"py": "python", "js": "javascript", "ts": "javascript", "java": "java",
                       "c": "c", "cpp": "c", "h": "c", "cs": "csharp", "sql": "sql",
                       "html": "html", "css": "css"}
FILE_TYPES = sorted(DOCUMENT_EXTENSIONS | IMAGE_EXTENSIONS)
IMAGE_WORDS = ("image", "picture", "photo", "pic", "colour", "color", "screenshot")

# ------------------------------------------------------------------ state --

state = st.session_state
state.setdefault("messages", [])
state.setdefault("documents", {})   # name -> Document
state.setdefault("images", {})      # name -> ImageInfo
state.setdefault("last_kind", None)  # "image" | "document"
state.setdefault("pending", None)    # prompt from a suggestion button
state.setdefault("last_wiki", None)    # (title, next paragraph) for "tell me more"
state.setdefault("last_images", None)  # (topic, count, page) for "more photos"
state.setdefault("last_answer", None)  # "wiki" | "images": what a plain "more" continues
state.setdefault("entity", None)       # what we're talking about, for "he", "it", "his"...
state.setdefault("entity_article", None)  # (title, url) when the entity has a Wikipedia article
state.setdefault("awaiting", None)     # "code" | "text" after "I will give you some code"
state.setdefault("user", None)         # logged-in account (None = guest)
state.setdefault("conversation_id", None)  # saved chat being continued

suggestion_slots = {}  # message index -> container for its follow-up buttons (this run)

MORE_REQUEST = (r"^(tell me more|more|show me more|show more|more please|more details|more info|"
                r"go on|continue|explain more|elaborate|another one|next)\W*$")

# ---------------------------------------------------------------- answers --


def answer_about_files(question):
    """Try the uploaded files first. Returns (text, source) or None."""
    q = question.lower()

    if state.images and (
        any(word in q for word in IMAGE_WORDS)
        or (state.last_kind == "image" and not state.documents)
    ):
        name, info = list(state.images.items())[-1]
        return info.answer(question), "image"

    if state.documents:
        # Prefer files the question names; otherwise search all of them
        docs = [d for n, d in state.documents.items() if n.lower() in q] or list(
            state.documents.values())
        best = max(((d.answer(question), d) for d in reversed(docs)),
                   key=lambda item: item[0][1])
        (text, score), doc = best
        if text and score >= MIN_ANSWER_SCORE:
            return text, f"file:{doc.name}"

    return None


def picture_answer(topic, count, page=1, generate=False):
    images = web.search_images(topic, count, page)
    if not images:
        if page > 1:
            return f"That's all the pictures I could find of **{topic}**.", "web-images", []
        return f"Sorry, I couldn't find pictures of **{topic}** right now.", "unknown", []

    state.last_images = (topic, count, page)
    state.last_answer = "images"

    if generate:
        intro = (f"I can't create new images, but here are real, openly licensed "
                 f"pictures of **{topic}**:")
    elif page > 1:
        intro = f"Here are more pictures of **{topic}**:"
    else:
        intro = f"Here are some openly licensed pictures of **{topic}**:"
    return intro + "\n\n_Say **more photos** for more._", "web-images", images


def visitor_timezone():
    """The visitor's timezone from their browser (e.g. "Asia/Kolkata"), or None."""
    try:
        zone = st.context.timezone
    except Exception:
        return None
    return zone if isinstance(zone, str) and zone else None


def remember(entity, article=None, description=None):
    """Set the conversation topic that pronouns refer to."""
    state.entity = entity
    state.entity_article = article
    state.entity_description = description
    state.entity_set_now = True  # this answer chose the topic (for follow-up buttons)


def web_answer(question, resolved):
    """Explicit internet requests. Returns (text, source, web_images) or None.

    `resolved` is the question with pronouns replaced ("show me his photos"
    -> "show me A. P. J. Abdul Kalam's photos").
    """
    q = question.strip().lower()

    # "Wikipedia Python": look it up there directly (used by the follow-up buttons)
    direct = re.match(r"^(?:search\s+)?wikipedia\s+(?:for\s+|about\s+|on\s+)?(.+)$", q)
    if direct:
        found = wikipedia_answer(direct.group(1))
        if found:
            return found
        return f"I couldn't find a Wikipedia article about **{direct.group(1)}**.", "unknown", []

    exchange = live.currency_request(question)
    if exchange:
        result = live.convert(*exchange)
        if result:
            return result, "currency", []
        return "Sorry, I couldn't get exchange rates right now. Please try again later.", "unknown", []

    city = live.world_time_request(question)
    if city:
        result = live.world_time(city)
        if result:
            return result, "world-time", []

    news_topic = live.news_request(question)
    if news_topic is not None:
        result = live.news(news_topic)
        if result:
            return result, "news", []
        return "Sorry, I couldn't get the news right now. Please try again later.", "unknown", []

    place = web.weather_request(question)
    if place:
        report = web.weather(place)
        if report:
            return report, "weather", []
        return f"Sorry, I couldn't get the weather for **{place}**.", "unknown", []

    word = web.define_request(question)
    if word:
        definition = web.define(word)
        if definition:
            return definition, "dictionary", []

    # "more photos", or a plain "more" right after a picture answer
    wants_more_pictures = is_more_request(q) or (
        re.match(MORE_REQUEST, q) and state.last_answer == "images")
    if wants_more_pictures and state.last_images:
        topic, count, page = state.last_images
        return picture_answer(topic, count, page + 1)

    # "show pictures also", "any pics?" -> pictures of what we're talking about
    count = bare_request(question)
    if count:
        if state.entity:
            return picture_answer(re.sub(r"'s$", "", state.entity), count)
        return ("Pictures of what? 🙂 Try something like *\"show me photos of the Taj Mahal\"*.",
                "unknown", [])

    request = web.image_request(resolved)
    if request:
        topic = re.sub(r"'s$", "", request.topic)
        if resolved == question:          # a new subject, not "his photos"
            remember(topic)
        return picture_answer(topic, request.count, generate=request.generate)

    if re.match(MORE_REQUEST, q) and state.last_wiki:
        title, start = state.last_wiki
        text, next_start = web.wikipedia_more(title, start)
        state.last_answer = "wiki"
        if text:
            state.last_wiki = (title, next_start)
            return f"**More about {title}:**\n\n{text}", "wikipedia", []
        return f"That's all I have about **{title}**.", "wikipedia", []

    return None


def wikipedia_answer(question):
    article = web.wikipedia(question)
    if not article:
        return None

    state.last_wiki = (article["title"], 2)  # the answer shows the first 2 paragraphs
    state.last_answer = "wiki"
    remember(article["title"], (article["title"], article["url"]), article.get("description"))
    corrected = (f"_Showing results for **{article['corrected']}**_\n\n"
                 if article.get("corrected") else "")
    text = (f"{corrected}**{article['title']}**\n\n{article['text']}\n\n"
            f"[Read the full article on Wikipedia]({article['url']}) · "
            "_say **tell me more** to continue_")
    images = [{"thumb": article["image"], "page": article["url"],
               "title": article["title"], "credit": "Wikipedia"}] if article["image"] else []
    return text, "wikipedia", images


def summarize_pasted_text(text):
    """Treat pasted text like an uploaded file: summary now, questions later."""
    state.pasted_count = state.get("pasted_count", 0) + 1
    name = f"Pasted text {state.pasted_count}.txt"
    try:
        document = Document(name, text.encode("utf-8"))
    except ValueError:
        return None
    state.documents[name] = document
    state.last_kind = "document"
    return document.overview(), f"file:{name}", []


def follow_up_from_article():
    """Answer the current follow-up from the remembered article, or None."""
    title, url = state.entity_article
    sentence = answer_from_article(title, state.current_resolved)
    if not sentence:
        return None
    state.last_answer = "wiki"
    return (f"{sentence}\n\n_From the Wikipedia article on [{title}]({url})_",
            "wikipedia", [])


def get_answer(question):
    """Returns (text, source, web_images)."""
    online = state.get("use_internet", True)
    state.entity_set_now = False

    # Pasted code is checked on the raw text, before chat-speak normalization
    # (which would turn a variable called "u" into "you")
    code, language = extract_code(question)
    if code:
        state.awaiting = None
        return explain_code(code, language), "code", []

    # The previous message announced what's coming ("I will give you some code")
    awaiting, state.awaiting = state.awaiting, None
    if awaiting in ("code", "text") and len(question.strip()) >= 30:
        if awaiting == "code" and "\n" in question.strip():
            return explain_code(question, "python"), "code", []
        summary = summarize_pasted_text(question)
        if summary:
            return summary

    if looks_like_long_text(question):
        summary = summarize_pasted_text(question)
        if summary:
            return summary

    # Chat-speak to plain English: "how r u" -> "how are you", "hik" -> "hi"
    question = normalize(question)

    # "explain me the code which I will give you" -> ask them to paste it
    upcoming = upcoming_content(question)
    if upcoming:
        kind, reply = upcoming
        state.awaiting = kind if kind in ("code", "text") else None
        return reply, None, []

    skill = skill_answer(question, visitor_timezone())
    if skill:
        return skill, "skill", []

    # Follow-ups: "when was he born?" -> "when was A. P. J. Abdul Kalam born?"
    resolved = resolve(question, state.entity, bool(state.documents or state.images))
    # A follow-up uses a pronoun ("when was he born") or names the current topic
    # ("When was A. P. J. Abdul Kalam born?", e.g. from a follow-up button)
    topic_name = clean_name(state.entity)[0].lower() if state.entity else ""
    is_follow_up = resolved != question or (
        bool(state.entity_article) and len(topic_name) > 2 and topic_name in question.lower())
    state.current_resolved = resolved

    if online:
        from_web = web_answer(question, resolved)
        if from_web:
            return from_web

    from_files = answer_about_files(question)
    if from_files:
        return (*from_files, [])

    # A follow-up about a Wikipedia topic: find the answer inside that article
    if is_follow_up and state.entity_article and online:
        from_article = follow_up_from_article()
        if from_article:
            return from_article

    # Answers added from the admin panel come before the dataset
    db = database()
    try:
        learned = knowledge.find_answer(db, resolved) if db else None
    except Exception as error:   # database down: answer from everything else
        database_failed(error)
        learned = None
    if learned:
        return learned[0], "dataset", []

    # "Write a poem about rain", "give me ideas for ...": a job for the AI model
    # ... and "make it shorter" right after an AI answer
    if online and (llm.is_task_request(question)
                   or (state.last_answer == "ai" and llm.is_continuation(question))):
        from_ai = ai_answer(question)
        if from_ai:
            return from_ai

    text, source = respond(resolved)

    # For follow-ups, the knowledge base must match what is being asked about
    # the topic ("born" in "when was Albert Einstein born"), not just the topic.
    if source == "dataset" and is_follow_up and online:
        asked = re.sub(re.escape(state.entity or ""), " ", resolved, flags=re.IGNORECASE)
        matched_question = retriever.search(resolved)[0][1]
        if not retriever.shares_word(asked, matched_question):
            source = "partial-follow-up"

    if source == "dataset":
        # Remember the subject, preferably from the matched question
        # ("albert einstien" matched "Who is Albert Einstein?")
        matched_question = retriever.search(resolved)[0][1]
        topic = remember_from_question(matched_question) or remember_from_question(resolved)
        if topic and topic.lower() not in ("you", "your name", "shivai"):
            remember(topic)
        return text, source, []

    # A follow-up about a topic without an article yet (e.g. after "taj mahal
    # photos"): look up the topic's own article, then search inside it
    if is_follow_up and not state.entity_article and online:
        article = web.wikipedia(state.entity)
        if article:
            remember(state.entity, (article["title"], article["url"]), article.get("description"))
            state.last_wiki = (article["title"], 2)
            from_article = follow_up_from_article()
            if from_article:
                return from_article

    # Knowledge base unsure about a coding question: try Stack Overflow
    if source != "dataset" and online and stackoverflow.is_coding_question(resolved):
        from_stackoverflow = stackoverflow.answer(resolved)
        if from_stackoverflow:
            return from_stackoverflow, "stackoverflow", []

    # "How do I make tea?": an encyclopedia intro isn't instructions, so the AI
    # model answers how-to questions before Wikipedia
    asks_how_to = re.match(r"^(how (to|do i|do you|can i|should i)|what is the best way to)\b",
                           resolved.strip(), re.IGNORECASE)
    if source != "dataset" and online and asks_how_to:
        from_ai = ai_answer(resolved)
        if from_ai:
            return from_ai

    # Knowledge base unsure or clueless: try Wikipedia
    if source != "dataset" and online:
        from_wikipedia = wikipedia_answer(resolved)
        if from_wikipedia:
            return from_wikipedia

    # Nothing found anywhere: let the AI model answer (marked "may be wrong")
    if source != "dataset" and online and not asks_how_to and web.worth_looking_up(resolved):
        from_ai = ai_answer(resolved)
        if from_ai:
            return from_ai

    if source == "unknown":
        if not web.worth_looking_up(resolved):
            text = ("I didn't quite get that. 🤔 Could you ask a full question? For example: "
                    "*\"What is machine learning?\"*, *\"Who is APJ Abdul Kalam?\"* or "
                    "*\"Show me photos of the Taj Mahal\"*.")
        elif state.documents or state.images:
            text = ("I couldn't find that in your uploaded files, my knowledge base "
                    "or Wikipedia. Try asking with words that appear in the file.")
        elif online:
            text = ("I couldn't find anything about that in my knowledge base or on "
                    "Wikipedia. Try rephrasing, or ask about a specific topic.")
    if source == "partial-follow-up":
        source = "dataset"  # nothing better found: keep the knowledge-base answer

    # Remember real questions ShivAI couldn't answer well, for the admin panel
    if source in ("unknown", "dataset-partial") and web.worth_looking_up(resolved):
        log_unanswered(question, "unknown" if source == "unknown" else "partial")
    return text, source, []


def ai_answer(question):
    """Answer from the ready-trained AI model, with the recent conversation as
    context. Returns (text, "ai", []) or None if the model isn't available."""
    global streamed_answer
    # The newest message is this question itself
    history = [(m["role"], m.get("content") or "") for m in state.messages[:-1]]

    def show(text_so_far):
        """Show the answer word by word while the model writes it."""
        global streamed_answer
        if live_answer_slot is None:
            return
        streamed_answer = True
        with live_answer_slot.container(), st.chat_message("assistant", avatar="🤖"):
            st.markdown(text_so_far + " ▌")

    try:
        text = llm.answer(question, history, on_text=show)
    except Exception:  # out of memory, download failed, ...
        text = None
    if not text:
        if live_answer_slot is not None:
            live_answer_slot.empty()
        streamed_answer = False
        return None
    state.last_answer = "ai"
    return text, "ai", []


# Where an AI answer appears while it is being written (set for each new question)
live_answer_slot = None
streamed_answer = False


def log_unanswered(question, reason):
    db = database()
    if db is None:
        return
    try:
        knowledge.log_question(db, question, reason)
    except Exception:
        pass  # logging must never break the chat


def add_files(files):
    """Read uploaded files. Returns (attachments, overview_markdown)."""
    attachments, overviews = [], []

    for file in files:
        data, ext = file.getvalue(), extension(file.name)
        try:
            if ext in IMAGE_EXTENSIONS:
                state.images[file.name] = ImageInfo(file.name, data)
                state.last_kind = "image"
                attachments.append({"name": file.name, "kind": "image", "data": data})
                overviews.append(state.images[file.name].describe())
            else:
                state.documents[file.name] = Document(file.name, data)
                state.last_kind = "document"
                attachments.append({"name": file.name, "kind": "document"})
                if ext in CODE_FILE_LANGUAGES:   # code files get a walkthrough
                    overviews.append(f"**{file.name}**\n\n" + explain_code(
                        data.decode("utf-8", errors="replace"), CODE_FILE_LANGUAGES[ext]))
                else:
                    overviews.append(state.documents[file.name].overview())
        except Exception as error:
            attachments.append({"name": file.name, "kind": "error"})
            overviews.append(f"⚠️ I couldn't read **{file.name}**: {error}")

    return attachments, "\n\n---\n\n".join(overviews)


# -------------------------------------------------------------- rendering --


def badge_html(source):
    if source and source.startswith("file:"):
        css, label = "b-file", f"📄 From {source[5:]}"
    else:
        css, label = BADGES.get(source, ("b-unknown", source or ""))
    return f'<span class="badge {css}">{html.escape(label)}</span>'   # file names come from users


def speak(markdown_text):
    """Read an answer aloud with the browser's built-in voice (no server, no key)."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", markdown_text)   # links
    text = re.sub(r"[*_#>`|]", "", text)
    text = re.sub(r"Say more photos for more\.?|say tell me more to continue", "", text)
    text = re.sub(r"\s+", " ", text).strip()[:1200]
    if not text:
        return
    payload = json.dumps(text).replace("</", "<\\/")
    st.iframe(
        f"""<script>
        const synth = window.parent.speechSynthesis || window.speechSynthesis;
        if (synth) {{
            synth.cancel();
            const utterance = new SpeechSynthesisUtterance({payload});
            utterance.lang = "en-US";
            utterance.rate = 1.0;
            synth.speak(utterance);
        }}
        </script>""",
        height=1,
    )


def render_attachments(attachments):
    # Images reopened from saved chats have no picture data, only a name
    images = [a for a in attachments if a["kind"] == "image" and a.get("data")]
    others = [a for a in attachments if a not in images]
    if images:
        cols = st.columns(min(len(images), 3))
        for col, image in zip(cols * 10, images):
            col.image(image["data"], caption=image["name"], width="stretch")
    if others:
        icon = {"document": "📄", "error": "⚠️", "image": "🖼️"}
        st.markdown("".join(f'<span class="chip">{icon[a["kind"]]} {html.escape(a["name"])}</span>'
                            for a in others), unsafe_allow_html=True)


def typewriter(text):
    """Reveal text word by word. (Not st.write_stream: it imports pandas,
    which this computer's security policy blocks.)"""
    placeholder = st.empty()
    words = text.split(" ")
    step = max(1, len(words) // 60)  # long answers animate in ~60 frames

    for i in range(step, len(words) + step, step):
        placeholder.markdown(" ".join(words[:i]) + " ▌")
        time.sleep(0.015)

    placeholder.markdown(text)


def safe_link(url):
    """Only web links: a "javascript:" link from a picture site could run code."""
    return url if url and re.match(r"https?://", url, re.I) else "#"


def render_web_images(images, source):
    if not images:
        return

    if source == "wikipedia":  # one article picture, shown small
        st.image(images[0]["thumb"], width=260)
        return

    cols = st.columns(3)
    for i, image in enumerate(images):
        with cols[i % 3]:
            st.image(image["thumb"], width="stretch")
            credit = html.escape(image.get("credit") or "")
            st.markdown(
                f'<div class="img-credit"><a href="{html.escape(safe_link(image["page"]))}" '
                f'target="_blank">{html.escape(image["title"])}</a><br>{credit}</div>',
                unsafe_allow_html=True)


def save_feedback(message, rating, suggestion=None):
    """Keep a rating in the database (a file only if the database is down)."""
    db = database()
    try:
        feedback.save(message.get("question"), message["content"], message.get("source"),
                      rating, suggestion, db=db)
    except Exception:  # e.g. the database dropped out: don't lose the rating
        feedback.save(message.get("question"), message["content"], message.get("source"),
                      rating, suggestion)


def on_rate(index):
    """Save a 👍/👎 when the user clicks it."""
    value = state.get(f"rate-{index}")
    message = state.messages[index]
    if value is None:
        message.pop("rating", None)
        return
    message["rating"] = "up" if value == 1 else "down"
    save_feedback(message, message["rating"])
    if message["rating"] == "down" and message.get("question"):
        log_unanswered(message["question"], "thumbs_down")


def render_feedback(message, index):
    st.feedback("thumbs", key=f"rate-{index}", on_change=on_rate, args=(index,))

    if message.get("rating") == "down" and not message.get("suggested"):
        with st.form(key=f"fix-form-{index}", border=False, clear_on_submit=True):
            suggestion = st.text_input(
                "What should ShivAI have answered? (optional)", key=f"fix-{index}",
                placeholder="Type the correct answer to help ShivAI learn…")
            if st.form_submit_button("Send") and suggestion.strip():
                save_feedback(message, "down", suggestion)
                message["suggested"] = True
                st.rerun()
    elif message.get("suggested"):
        st.caption("✅ Thanks! Your answer was saved and will be reviewed.")


def render_message(message, animate=False, index=None):
    avatar = "🧑" if message["role"] == "user" else "🤖"
    with st.chat_message(message["role"], avatar=avatar):
        if message.get("voice"):
            st.markdown('<span class="chip">🎤 Voice message</span>', unsafe_allow_html=True)
        render_attachments(message.get("attachments", []))
        if message.get("source") == "wikipedia":
            render_web_images(message.get("web_images"), "wikipedia")
        if message["content"]:
            if animate and state.get("typing", True):
                typewriter(message["content"])
            else:
                st.markdown(message["content"])
        if message.get("source") != "wikipedia":
            render_web_images(message.get("web_images"), message.get("source"))
        if message.get("source") and state.get("show_sources", True):
            st.markdown(badge_html(message["source"]), unsafe_allow_html=True)
        if message["role"] == "assistant" and index is not None and message.get("question"):
            render_feedback(message, index)
        # A slot for follow-up buttons; only the latest answer's slot is filled,
        # at the end of the page (render_follow_up_buttons)
        if message.get("suggestions") and index is not None:
            suggestion_slots[index] = st.container()


def render_follow_up_buttons():
    last = len(state.messages) - 1
    slot = suggestion_slots.get(last)
    if slot is None:
        return
    suggestions = state.messages[last]["suggestions"]
    with slot:
        cols = st.columns(len(suggestions))
        for j, (label, follow_up) in enumerate(suggestions):
            if cols[j].button(label, key=f"follow-up-{last}-{j}", width="stretch"):
                state.pending = follow_up
                st.rerun()


# ------------------------------------------------------------------ admin --


def get_admin_password():
    """The admin password from the ADMIN_PASSWORD environment variable (containers)
    or Streamlit secrets, or None when not configured."""
    if os.environ.get("ADMIN_PASSWORD"):
        return os.environ["ADMIN_PASSWORD"]
    try:
        return st.secrets.get("admin_password")
    except Exception:  # no secrets file
        return None


ADMIN_MAX_TRIES = 5          # wrong admin passwords allowed ...
ADMIN_TRY_WINDOW = 15 * 60   # ... in this many seconds, across all visitors


@st.cache_resource
def _admin_tries():
    """Times of recent wrong admin passwords, shared by every visitor (so a new
    tab or browser doesn't get new tries)."""
    return {"times": [], "lock": threading.Lock()}


def admin_wait_seconds(now=None):
    """Seconds until the admin password may be tried again (0 = now)."""
    now = now or time.time()
    tries = _admin_tries()
    with tries["lock"]:
        tries["times"] = [t for t in tries["times"] if now - t < ADMIN_TRY_WINDOW]
        if len(tries["times"]) < ADMIN_MAX_TRIES:
            return 0
        return int(tries["times"][0] + ADMIN_TRY_WINDOW - now) + 1


def note_wrong_admin_password():
    tries = _admin_tries()
    with tries["lock"]:
        tries["times"].append(time.time())


def check_admin_password(admin_password):
    """Check the admin box once each time its text changes (not on every rerun,
    so a wrong password left in the box counts only once)."""
    state = st.session_state
    entered = state.get("admin-pw") or ""
    state.admin_wait = 0
    if not entered:
        state.admin_result = None
        return
    wait = admin_wait_seconds()
    if wait:
        state.admin_result, state.admin_wait = False, wait
    elif password_matches(entered, admin_password):
        state.admin_result = True
    else:
        state.admin_result = False
        note_wrong_admin_password()


def password_matches(entered, expected):
    """Constant-time check that also works with letters like ä and with a
    number written in secrets (admin_password = 1234)."""
    return hmac.compare_digest(str(entered).encode("utf-8"), str(expected).encode("utf-8"))


REASON_LABELS = {"unknown": "❓ no answer", "partial": "🤔 weak match", "thumbs_down": "👎"}


def close_admin():
    state.admin_open = False


@st.dialog("🛠️ Admin", width="large", on_dismiss=close_admin)
def admin_dialog():
    db = database()
    if db is None:
        st.error("The database is unavailable.")
        return
    c1, c2 = st.columns([4, 1])
    c1.markdown(f"**🤖 AI model:** {llm.status()}")
    if "resting" in llm.status() and c2.button("Wake up", key="ai-wake-up",
                                               help="End the AI's rest now"):
        llm.wake_up()
        st.rerun()
    unanswered_tab, answers_tab, feedback_tab = st.tabs(
        ["❓ Unanswered questions", "📚 Added answers", "👍👎 Feedback"])

    with unanswered_tab:
        render_unanswered(db)
    with answers_tab:
        render_added_answers(db)
    with feedback_tab:
        render_admin_panel()


def render_unanswered(db):
    st.caption("Questions ShivAI couldn't answer well, most-asked first. Write an answer "
               "and ShivAI will use it right away. (Only the question is stored, not who asked.)")
    questions = knowledge.top_unanswered(db)
    if not questions:
        st.success("🎉 No open questions right now.")

    for i, item in enumerate(questions):
        reasons = ", ".join(REASON_LABELS.get(r, r) for r in item["reasons"])
        with st.container(border=True):
            st.markdown(f"**{item['question']}**  \n"
                        f"Asked {item['count']}× · {reasons} · last {item['last_asked'][:16].replace('T', ' ')}")
            with st.form(f"answer-form-{i}", border=False, clear_on_submit=True):
                answer = st.text_area("Answer", key=f"answer-{i}", height=80,
                                      placeholder="Type the answer ShivAI should give…")
                c1, c2 = st.columns(2)
                add = c1.form_submit_button("✅ Add to knowledge base", type="primary", width="stretch")
                skip = c2.form_submit_button("🗑 Dismiss", width="stretch")
                if add:
                    try:
                        knowledge.add_answer(db, item["question"], answer, admin_name())
                        st.success("Added. ShivAI now knows this.")
                        st.rerun(scope="fragment")
                    except knowledge.KnowledgeError as error:
                        st.error(str(error))
                elif skip:
                    knowledge.dismiss(db, item["normalized"])
                    st.rerun(scope="fragment")

    with st.expander("➕ Add any question and answer"):
        with st.form("manual-answer-form", border=False, clear_on_submit=True):
            question = st.text_input("Question", key="manual-question")
            answer = st.text_area("Answer", key="manual-answer", height=80)
            if st.form_submit_button("Add to knowledge base", type="primary"):
                try:
                    knowledge.add_answer(db, question, answer, admin_name())
                    st.success("Added.")
                except knowledge.KnowledgeError as error:
                    st.error(str(error))


def render_added_answers(db):
    entries = knowledge.list_answers(db)
    st.caption(f"{len(entries)} answer{'s' if len(entries) != 1 else ''} added from this panel. "
               "They're stored in the database and checked before the built-in knowledge.")
    for entry in entries:
        with st.container(border=True):
            c1, c2 = st.columns([6, 1])
            c1.markdown(f"**Q:** {entry['question']}  \n**A:** {entry['answer']}")
            if c2.button("🗑", key=f"delete-answer-{entry['id']}", help="Delete this answer"):
                knowledge.delete_answer(db, entry["id"])
                st.rerun(scope="fragment")


def admin_name():
    user = state.get("user")
    return user["username"] if user else "admin"


def render_admin_panel():
    db = database()
    if feedback.FEEDBACK_FILE.exists():   # ratings saved to the old file: move them over
        try:
            feedback.import_file(db)
        except Exception:
            pass
    records = feedback.latest_per_question(feedback.load(db))
    stats = feedback.summary(records)
    a, b, c = st.columns(3)
    a.metric("👍", stats["up"])
    b.metric("👎", stats["down"])
    c.metric("Fixes", stats["suggestions"])

    disliked = [r for r in records if r["rating"] == "down"][-15:]
    if disliked:
        st.markdown("**Recent 👎 answers**")
        for record in reversed(disliked):
            line = f"- **Q:** {record['question']}  \n  **A:** {record['answer'][:90]}…"
            if record.get("suggestion"):
                line += f"  \n  **Fix:** {record['suggestion']}"
            st.markdown(line)

    if records:
        st.download_button("⬇️ All feedback (.jsonl)", feedback.to_jsonl(feedback.load(db)),
                           file_name="shivai-feedback.jsonl", width="stretch")
        conversations = feedback.to_conversations(records)
        if conversations.strip():
            st.download_button("⬇️ New knowledge (.txt)", conversations,
                               file_name="new_conversations.txt", width="stretch",
                               help="Fixes and liked Wikipedia answers in dataset format. "
                                    "Add with: python merge_dataset.py new_conversations.txt")


# ---------------------------------------------------------------- sidebar --

# The AI model: notice a crash of the last run and start loading in the
# background (only when internet use is on; cheap after the first time)
if state.get("use_internet", True):
    llm.start(database())

with st.sidebar:
    st.markdown('<div class="side-brand">🤖 <span>ShivAI</span></div>', unsafe_allow_html=True)
    st.caption("A chatbot built from scratch, with a small open-source AI. No API keys.")

    chat_list_slot = render_account_sidebar()

    if st.button("✨  New chat", width="stretch", type="primary"):
        reset_chat()
        st.rerun()

    if state.entity:
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"🧠 Talking about **{state.entity}**")
        if c2.button("✕", key="forget-topic", help="Forget this topic"):
            remember(None)
            st.rerun()

    st.markdown("#### 📎 Your files")
    if not state.documents and not state.images:
        st.caption("Attach files with the 📎 button in the chat box: "
                   "PDF, Word, text, code, CSV or images.")
    for name in list(state.documents) + list(state.images):
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"{'🖼️' if name in state.images else '📄'} {name}")
        if c2.button("✕", key=f"remove-{name}", help=f"Remove {name}"):
            state.documents.pop(name, None)
            state.images.pop(name, None)
            st.rerun()

    st.markdown("#### 📊 Stats")
    m1, m2 = st.columns(2)
    m1.metric("Knowledge", f"{len(retriever.pairs):,}")
    m2.metric("Messages", len(state.messages))

    st.markdown("#### ⚙️ Settings")
    st.toggle("Use internet", value=True, key="use_internet",
              help="Wikipedia answers, picture search, weather and definitions. "
                   "When on, questions the knowledge base can't answer are sent "
                   "to these free public services.")
    st.toggle("Read answers aloud", value=False, key="read_aloud",
              help="Uses your browser's built-in voice.")
    st.toggle("Typing animation", value=True, key="typing")
    st.toggle("Show answer sources", value=True, key="show_sources")

    if state.messages:
        transcript = "\n\n".join(
            f"**{'You' if m['role'] == 'user' else 'ShivAI'}:** {m['content']}"
            for m in state.messages)
        st.download_button("💾  Download chat", transcript, width="stretch",
                           file_name=f"shivai-chat-{datetime.now():%Y%m%d-%H%M}.md")

    admin_password = get_admin_password()
    if admin_password:
        with st.expander("🛠️ Admin"):
            entered = st.text_input("Admin password", type="password", key="admin-pw",
                                    on_change=check_admin_password, args=(admin_password,))
            if entered and state.get("admin_result") is None:
                check_admin_password(admin_password)   # typed before the page loaded
            wait = state.get("admin_wait")
            if entered and state.get("admin_result") is True:
                db = database()
                try:
                    open_count = len(knowledge.top_unanswered(db, limit=100)) if db else 0
                except Exception as error:
                    database_failed(error)
                    open_count = 0
                if st.button(f"Open admin panel ({open_count} open question"
                             f"{'s' if open_count != 1 else ''})", key="open-admin",
                             type="primary", width="stretch"):
                    state.admin_open = True
            elif entered and wait:
                st.error(f"Too many wrong passwords. Try again in {max(1, round(wait / 60))} min.")
            elif entered:
                st.error("Wrong password.")
    if (state.get("admin_open") and admin_password and state.get("admin_result") is True
            and password_matches(state.get("admin-pw") or "", admin_password)):
        admin_dialog()

    with st.expander("ℹ️ How ShivAI works"):
        st.markdown(
            "- **Knowledge base:** finds the closest question among "
            f"{len(retriever.pairs):,} conversations (TF-IDF search).\n"
            "- **Skills:** math, unit conversion and date/time.\n"
            "- **Files:** reads PDFs, Word, text and CSV, and answers with the most "
            "relevant sentences.\n"
            "- **Images:** size, colors, brightness and camera details. It can't "
            "recognise objects.\n"
            "- **Internet** (optional): Wikipedia for questions outside the knowledge "
            "base, Openverse and Wikimedia Commons for pictures, Open-Meteo for "
            "weather, Free Dictionary API for definitions, Frankfurter for exchange "
            "rates, Google News for headlines and Stack Overflow for coding questions.\n"
            "- **AI model** (optional): writing tasks and questions nothing else can "
            "answer go to Qwen2.5-0.5B-Instruct, a small open-source model that runs "
            "on this server. Its answers are marked as AI-generated and may be wrong.\n"
            "- **Voice:** speech is turned into text on the server with the offline "
            "Vosk model; answers can be read aloud by your browser.\n"
            "- **Memory:** follow-ups like \"when was he born?\" refer to the current topic.\n"
            "- No paid AI service or API key is used; nothing is sent to an AI company.\n"
            "- 👍/👎 ratings and suggested answers are saved, together with the "
            "question, so the developer can improve ShivAI.\n"
            "- Questions ShivAI couldn't answer are saved (just the question, not who "
            "asked) so new answers can be added.\n\n"
            "_Includes data from [databricks-dolly-15k]"
            "(https://huggingface.co/datasets/databricks/databricks-dolly-15k) "
            "by Databricks, Inc., licensed under "
            "[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)._")

# ------------------------------------------------------------------- main --

submission = st.chat_input(
    "Ask ShivAI anything, attach a file, or tap 🎤 to speak…",
    accept_file="multiple",
    file_type=FILE_TYPES,
    accept_audio=True,
    audio_sample_rate=16000,
)

voice_error = None
spoken = False
if state.pending:
    prompt, files = state.pending, []
    state.pending = None
elif submission:
    prompt, files = (submission.text or "").strip(), submission.files
    audio = submission.get("audio") if hasattr(submission, "get") else None
    if audio and not prompt:
        first_time = not (speech.MODEL_DIR / "am" / "final.mdl").exists()
        with st.spinner("🎤 Setting up voice input (first time only, about 30 seconds)…"
                        if first_time else "🎤 Listening…"):
            try:
                prompt = speech.transcribe(audio.getvalue())
                spoken = True
            except speech.SpeechError as error:
                voice_error = f"Sorry, voice input isn't working right now. {error}"
        if spoken and not prompt:
            voice_error = ("I couldn't make out any words. Try again, speaking clearly "
                           "and a little closer to the microphone.")
else:
    prompt, files = None, []

if voice_error:
    st.toast(voice_error, icon="🎤")

if not state.messages and not (prompt or files):
    st.markdown(
        """
<div class="hero">
  <div class="logo">🤖</div>
  <h1>ShivAI</h1>
  <p>Your from-scratch assistant. Ask anything, search pictures, or drop in a file.</p>
</div>
<div class="cards">
  <div class="card">💬<b>Chat</b><span>Programming, science, general knowledge &amp; small talk</span></div>
  <div class="card">🌐<b>Wikipedia answers</b><span>Millions of topics, with pictures and "tell me more"</span></div>
  <div class="card">🖼️<b>Picture search</b><span>"Show me pictures of…" with credits</span></div>
  <div class="card">🌦️<b>Live weather</b><span>Any city in the world</span></div>
  <div class="card">📄<b>Read files</b><span>Summarize and question PDF, Word, CSV &amp; text</span></div>
  <div class="card">🎤<b>Voice</b><span>Tap the mic and ask out loud, and hear answers read back</span></div>
</div>
""",
        unsafe_allow_html=True,
    )

    suggestions = ["👋 Hi there!", "🌐 Who is APJ Abdul Kalam?",
                   "🖼️ Show me pictures of red pandas", "🌦️ Weather in Bengaluru",
                   "📖 Define serendipity", "🧮 What is 128 * 46?"]
    cols = st.columns(3)
    for i, suggestion in enumerate(suggestions):
        if cols[i % 3].button(suggestion, key=f"suggest-{i}"):
            state.pending = suggestion.split(" ", 1)[1]
            st.rerun()

for i, message in enumerate(state.messages):
    render_message(message, index=i)

if prompt or files:
    attachments, overview = add_files(files) if files else ([], "")

    user_message = {"role": "user", "content": prompt, "attachments": attachments,
                    "voice": spoken}
    state.messages.append(user_message)
    save_message(user_message)
    render_message(user_message)

    web_images = []
    live_answer_slot = st.empty()   # an AI answer is shown here while it's written
    with st.spinner("ShivAI is thinking…"):
        if prompt:
            reply, source, web_images = get_answer(prompt)
        else:
            reply = overview
            source = "image" if state.last_kind == "image" and len(files) == 1 else None
            if len(files) == 1 and state.last_kind == "document":
                source = f"file:{files[0].name}"

    # Follow-up buttons (topic-based ones only when this answer is about that topic)
    topic_is_current = state.get("entity_set_now") or source in ("wikipedia", "web-images")
    suggestion_list = follow_ups(source if prompt or (source or "").startswith("file:") else None,
                                 state.get("entity") if topic_is_current else None,
                                 state.get("entity_description"), prompt or "")
    assistant_message = {"role": "assistant", "content": reply, "source": source,
                         "web_images": web_images, "question": prompt,
                         "suggestions": suggestion_list}
    state.messages.append(assistant_message)
    save_message(assistant_message)
    # A streamed AI answer was already seen word by word: show it in full at once
    live_answer_slot.empty()
    render_message(assistant_message, animate=not streamed_answer, index=len(state.messages) - 1)
    streamed_answer = False

    if state.get("read_aloud"):
        speak(reply)

# Follow-up buttons go under the latest answer only
render_follow_up_buttons()

# Saved chats are listed last, so a chat started on this page is included
render_chat_list(chat_list_slot)
