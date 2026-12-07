"""Login / sign-up window, account settings and saved chats for the Streamlit app.

Login is optional: guests can chat; logged-in users get their chats saved.
"""

import re

import streamlit as st

from model import auth
from model.auth import AuthError
from model.database import get_database

PASSWORD_HELP = ("At least 8 characters, with a letter and a number. "
                 "Not a common password, and not containing your username.")
CHAT_STATE_KEYS = ("last_kind", "last_wiki", "last_images", "last_answer",
                   "entity", "entity_article", "awaiting")


def database():
    """The shared database, or None if it can't be reached (shown as a warning)."""
    try:
        return get_database()
    except Exception as error:  # e.g. wrong DATABASE_URL or Postgres down
        st.session_state.database_error = _redact(f"{type(error).__name__}: {error}")
        return None


def _redact(text):
    """Hide passwords in connection strings before showing an error."""
    text = re.sub(r"://[^@/\s]+@", "://***@", text)
    return re.sub(r"(password[\"']?\s*[:=]\s*)[^\s,;]+", r"\1***", text, flags=re.I)[:300]


def current_user():
    return st.session_state.get("user")


# ------------------------------------------------------------ saving chats --

def _storable(message):
    """A message without image bytes, ready for the database."""
    extra = {}
    for key in ("web_images", "question", "voice"):
        if message.get(key):
            extra[key] = message[key]
    attachments = [{"name": a["name"], "kind": a["kind"]} for a in message.get("attachments", [])]
    if attachments:
        extra["attachments"] = attachments
    return extra


def save_message(message):
    """Save a chat message for a logged-in user (guests: nothing is saved)."""
    user, db = current_user(), database()
    if not user or not db:
        return
    state = st.session_state
    try:
        if not state.get("conversation_id"):
            first_user_text = next((m["content"] for m in state.messages
                                    if m["role"] == "user" and m.get("content")), None)
            state.conversation_id = db.create_conversation(user["id"], first_user_text or "New chat")
        db.add_message(user["id"], state.conversation_id, message["role"], message.get("content", ""),
                       message.get("source"), _storable(message))
    except Exception as error:
        st.toast(f"Couldn't save this message: {error}", icon="⚠️")


def _save_guest_chat_to_account():
    """After logging in, keep the chat the person had as a guest."""
    state = st.session_state
    if not state.get("messages") or state.get("conversation_id"):
        return
    for message in state.messages:
        save_message(message)


def reset_chat():
    state = st.session_state
    state.messages = []
    state.documents = {}
    state.images = {}
    state.conversation_id = None
    for key in CHAT_STATE_KEYS:
        state[key] = None


def open_conversation(conversation_id):
    user, db = current_user(), database()
    if not user or not db:
        return
    reset_chat()
    st.session_state.messages = db.load_messages(user["id"], conversation_id)
    st.session_state.conversation_id = conversation_id


# ----------------------------------------------------------- login window --

def _logged_in(user):
    st.session_state.user = {"id": user.id, "username": user.username,
                             "display_name": user.display_name, "email": user.email}
    _save_guest_chat_to_account()


@st.dialog("Welcome to ShivAI 👋")
def auth_dialog():
    db = database()
    if db is None:
        st.error("Accounts are unavailable right now (the database can't be reached). "
                 "You can keep chatting as a guest.")
        if st.session_state.get("database_error"):
            st.caption(f"Details: `{st.session_state.database_error}`")
        return

    st.caption("Log in to save your chats. You can also keep chatting as a guest.")
    login_tab, signup_tab = st.tabs(["🔐 Log in", "✨ Sign up"])

    with login_tab:
        with st.form("login-form", border=False):
            identifier = st.text_input("Username or email", key="login-identifier",
                                       autocomplete="username")
            password = st.text_input("Password", type="password", key="login-password",
                                     autocomplete="current-password")
            if st.form_submit_button("Log in", type="primary", width="stretch"):
                try:
                    _logged_in(auth.log_in(db, identifier, password))
                    st.session_state.auth_notice = "login"
                    st.rerun()
                except AuthError as error:
                    st.error(str(error))

    with signup_tab:
        with st.form("signup-form", border=False):
            username = st.text_input("Username", key="signup-username", max_chars=20,
                                     help="3–20 characters: letters, numbers and _. Starts with a letter.",
                                     autocomplete="username")
            email = st.text_input("Email (optional)", key="signup-email", autocomplete="email",
                                  help="Lets you log in with your email too.")
            new_password = st.text_input("Password", type="password", key="signup-password",
                                         help=PASSWORD_HELP, autocomplete="new-password")
            confirm = st.text_input("Confirm password", type="password", key="signup-confirm",
                                    autocomplete="new-password")
            st.caption(PASSWORD_HELP)
            if st.form_submit_button("Create account", type="primary", width="stretch"):
                try:
                    _logged_in(auth.sign_up(db, username, new_password, confirm, email))
                    st.session_state.auth_notice = "signup"
                    st.rerun()
                except AuthError as error:
                    st.error(str(error))


# ---------------------------------------------------------------- sidebar --

def render_account_sidebar():
    """Account box at the top of the sidebar. Returns a slot for the chat list,
    which the app fills with render_chat_list() at the end of the page, after
    the newest message has been saved."""
    state = st.session_state
    user = current_user()

    notice = state.pop("auth_notice", None)
    if notice and user:
        st.toast(f"{'Welcome' if notice == 'signup' else 'Welcome back'}, "
                 f"{user['display_name']}! Your chats will be saved.", icon="✅")

    if not user:
        st.markdown("👤 **Guest**")
        if st.button("🔐  Log in / Sign up", width="stretch", key="open-auth"):
            auth_dialog()
        st.caption("Guests can chat freely. Log in to save your chats.")
        if state.get("database_error"):
            st.caption("⚠️ Accounts are unavailable right now.")
        return None

    c1, c2 = st.columns([3, 2])
    c1.markdown(f"👤 **{user['display_name']}**")
    if c2.button("Log out", key="logout", width="stretch"):
        state.user = None
        reset_chat()
        st.rerun()

    chat_list_slot = st.container()
    _render_account_settings(user)
    return chat_list_slot


def render_chat_list(slot):
    """Fill the chat-list slot (see render_account_sidebar)."""
    user, db = current_user(), database()
    if slot is None or not user or not db:
        return
    state = st.session_state
    conversations = db.list_conversations(user["id"])
    with slot, st.expander(f"💬 Your chats ({len(conversations)})", expanded=bool(conversations)):
        if not conversations:
            st.caption("Your conversations will appear here.")
        for conversation in conversations:
            is_open = conversation["id"] == state.get("conversation_id")
            c1, c2 = st.columns([5, 1])
            if c1.button(("▶ " if is_open else "") + conversation["title"],
                         key=f"chat-{conversation['id']}", width="stretch",
                         type="secondary", disabled=is_open):
                open_conversation(conversation["id"])
                st.rerun()
            if c2.button("🗑", key=f"delete-chat-{conversation['id']}", help="Delete this chat"):
                db.delete_conversation(user["id"], conversation["id"])
                if is_open:
                    reset_chat()
                st.rerun()


def _render_account_settings(user):
    state = st.session_state
    db = database()
    with st.expander("⚙️ Account"):
        if user.get("email"):
            st.caption(f"Email: {user['email']}")
        with st.form("change-password-form", clear_on_submit=True):
            st.markdown("**Change password**")
            current = st.text_input("Current password", type="password", key="cp-current")
            new = st.text_input("New password", type="password", key="cp-new", help=PASSWORD_HELP)
            confirm = st.text_input("Confirm new password", type="password", key="cp-confirm")
            if st.form_submit_button("Update password"):
                try:
                    auth.change_password(db, user["id"], current, new, confirm)
                    st.success("Password updated.")
                except AuthError as error:
                    st.error(str(error))

        with st.form("delete-account-form", clear_on_submit=True):
            st.markdown("**Delete account**")
            st.caption("Deletes your account and all saved chats. This can't be undone.")
            password = st.text_input("Password", type="password", key="da-password")
            sure = st.checkbox("Yes, delete my account", key="da-sure")
            if st.form_submit_button("Delete my account"):
                if not sure:
                    st.error("Tick the box to confirm.")
                else:
                    try:
                        auth.delete_account(db, user["id"], password)
                        state.user = None
                        reset_chat()
                        st.rerun()
                    except AuthError as error:
                        st.error(str(error))
