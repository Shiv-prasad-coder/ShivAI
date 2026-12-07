"""ShivAI chat app.  Run with:  python -m streamlit run app.py"""

import time
from datetime import datetime

import streamlit as st

from model.documents import DOCUMENT_EXTENSIONS, MIN_ANSWER_SCORE, Document, extension
from model.generate import respond, retriever
from model.images import IMAGE_EXTENSIONS, ImageInfo
from model.skills import skill_answer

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
}
FILE_TYPES = sorted(DOCUMENT_EXTENSIONS | IMAGE_EXTENSIONS)
IMAGE_WORDS = ("image", "picture", "photo", "pic", "colour", "color", "screenshot")

# ------------------------------------------------------------------ state --

state = st.session_state
state.setdefault("messages", [])
state.setdefault("documents", {})   # name -> Document
state.setdefault("images", {})      # name -> ImageInfo
state.setdefault("last_kind", None)  # "image" | "document"
state.setdefault("pending", None)    # prompt from a suggestion button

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


def get_answer(question):
    skill = skill_answer(question)
    if skill:
        return skill, "skill"

    from_files = answer_about_files(question)
    if from_files:
        return from_files

    text, source = respond(question)
    if source == "unknown" and (state.documents or state.images):
        text = ("I couldn't find that in your uploaded files or in my knowledge base. "
                "Try asking with words that appear in the file.")
    return text, source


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
    return f'<span class="badge {css}">{label}</span>'


def render_attachments(attachments):
    images = [a for a in attachments if a["kind"] == "image"]
    others = [a for a in attachments if a["kind"] != "image"]
    if images:
        cols = st.columns(min(len(images), 3))
        for col, image in zip(cols * 10, images):
            col.image(image["data"], caption=image["name"], width="stretch")
    if others:
        icon = {"document": "📄", "error": "⚠️"}
        st.markdown("".join(f'<span class="chip">{icon[a["kind"]]} {a["name"]}</span>'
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


def render_message(message, animate=False):
    avatar = "🧑" if message["role"] == "user" else "🤖"
    with st.chat_message(message["role"], avatar=avatar):
        render_attachments(message.get("attachments", []))
        if message["content"]:
            if animate and state.get("typing", True):
                typewriter(message["content"])
            else:
                st.markdown(message["content"])
        if message.get("source") and state.get("show_sources", True):
            st.markdown(badge_html(message["source"]), unsafe_allow_html=True)


# ---------------------------------------------------------------- sidebar --

with st.sidebar:
    st.markdown('<div class="side-brand">🤖 <span>ShivAI</span></div>', unsafe_allow_html=True)
    st.caption("A chatbot built from scratch. No API keys.")

    if st.button("✨  New chat", width="stretch", type="primary"):
        for key in ("messages", "documents", "images"):
            state[key] = [] if key == "messages" else {}
        state.last_kind = None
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
    st.toggle("Typing animation", value=True, key="typing")
    st.toggle("Show answer sources", value=True, key="show_sources")

    if state.messages:
        transcript = "\n\n".join(
            f"**{'You' if m['role'] == 'user' else 'ShivAI'}:** {m['content']}"
            for m in state.messages)
        st.download_button("💾  Download chat", transcript, width="stretch",
                           file_name=f"shivai-chat-{datetime.now():%Y%m%d-%H%M}.md")

    with st.expander("ℹ️ How ShivAI works"):
        st.markdown(
            "- **Knowledge base:** finds the closest question among "
            f"{len(retriever.pairs):,} conversations (TF-IDF search).\n"
            "- **Skills:** math and date/time.\n"
            "- **Files:** reads PDFs, Word, text and CSV, and answers with the most "
            "relevant sentences.\n"
            "- **Images:** size, colors, brightness and camera details. It can't "
            "recognise objects.\n"
            "- No external AI service or API key is used.\n\n"
            "_Includes data from [databricks-dolly-15k]"
            "(https://huggingface.co/datasets/databricks/databricks-dolly-15k) "
            "by Databricks, Inc., licensed under "
            "[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)._")

# ------------------------------------------------------------------- main --

submission = st.chat_input(
    "Ask ShivAI anything, or attach a file…",
    accept_file="multiple",
    file_type=FILE_TYPES,
)

if state.pending:
    prompt, files = state.pending, []
    state.pending = None
elif submission:
    prompt, files = (submission.text or "").strip(), submission.files
else:
    prompt, files = None, []

if not state.messages and not (prompt or files):
    st.markdown(
        """
<div class="hero">
  <div class="logo">🤖</div>
  <h1>ShivAI</h1>
  <p>Your from-scratch assistant. Ask a question or drop in a file.</p>
</div>
<div class="cards">
  <div class="card">💬<b>Chat</b><span>Programming, science, general knowledge &amp; small talk</span></div>
  <div class="card">📄<b>Read files</b><span>Summarize and ask questions about PDF, Word, CSV &amp; text</span></div>
  <div class="card">🖼️<b>Analyze images</b><span>Size, main colors, brightness &amp; photo details</span></div>
</div>
""",
        unsafe_allow_html=True,
    )

    suggestions = ["👋 Hi there!", "🔁 What is recursion?",
                   "🧮 What is 128 * 46?", "😂 Tell me a joke"]
    cols = st.columns(2)
    for i, suggestion in enumerate(suggestions):
        if cols[i % 2].button(suggestion, key=f"suggest-{i}"):
            state.pending = suggestion.split(" ", 1)[1]
            st.rerun()

for message in state.messages:
    render_message(message)

if prompt or files:
    attachments, overview = add_files(files) if files else ([], "")

    user_message = {"role": "user", "content": prompt, "attachments": attachments}
    state.messages.append(user_message)
    render_message(user_message)

    with st.spinner("ShivAI is thinking…"):
        if prompt:
            reply, source = get_answer(prompt)
        else:
            reply = overview
            source = "image" if state.last_kind == "image" and len(files) == 1 else None
            if len(files) == 1 and state.last_kind == "document":
                source = f"file:{files[0].name}"

    assistant_message = {"role": "assistant", "content": reply, "source": source}
    state.messages.append(assistant_message)
    render_message(assistant_message, animate=True)
