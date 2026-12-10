"""Login / sign-up window, account settings and saved chats for the Streamlit app.

Login is optional: guests can chat; logged-in users get their chats saved.
"""

import re
from datetime import datetime, timezone

import streamlit as st

from model import auth
from model.auth import AuthError, EmailNotVerified
from model.database import get_database
from model.mailer import EmailError, get_mailer

PASSWORD_HELP = ("At least 8 characters, with a letter and a number. "
                 "Not a common password, and not containing your username.")
CHAT_STATE_KEYS = ("last_kind", "last_wiki", "last_images", "last_answer",
                   "entity", "entity_article", "awaiting")


def database():
    """The shared database, or None if it can't be reached (shown as a warning)."""
    try:
        db = get_database()
    except Exception as error:  # e.g. wrong DATABASE_URL or Postgres down
        st.session_state.database_error = _redact(f"{type(error).__name__}: {error}")
        return None
    st.session_state.pop("database_error", None)   # it works again
    return db


DB_DOWN = "Couldn't reach the database just now. Please try again in a moment."


def database_failed(error):
    """Note a failed database call (shown in the sidebar) without crashing the page."""
    st.session_state.database_error = _redact(f"{type(error).__name__}: {error}")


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
        st.toast(f"Couldn't save this message: {_redact(str(error))}", icon="⚠️")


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
    try:
        messages = db.load_messages(user["id"], conversation_id)
    except Exception as error:
        database_failed(error)
        st.toast(DB_DOWN, icon="⚠️")
        return
    reset_chat()
    st.session_state.messages = messages
    st.session_state.conversation_id = conversation_id


# ----------------------------------------------------------- login window --
#
# The window has steps, kept in st.session_state.auth_flow:
#   None                               -> tabs: Log in / Sign up / Forgot password
#   {"step": "verify", "user_id", ...} -> enter the code sent to the email
#   {"step": "add_email", "user_id"}   -> older account without email: add one
#   {"step": "reset", "identifier"}    -> enter the reset code and a new password
# The window stays open across reruns while st.session_state.auth_open is True.

def _logged_in(user):
    st.session_state.user = {"id": user.id, "username": user.username,
                             "display_name": user.display_name, "email": user.email}
    st.session_state.logged_in_at = datetime.now(timezone.utc)
    _save_guest_chat_to_account()


def _check_still_logged_in():
    """Log this tab out if the account was deleted, or "log out of all devices",
    a password change or a reset happened elsewhere after it logged in."""
    state = st.session_state
    user, db = current_user(), database()
    if not user or not db:
        return
    try:
        valid = auth.still_logged_in(db, user["id"], state.get("logged_in_at"))
    except Exception as error:   # database trouble: don't log people out for it
        database_failed(error)
        return
    if not valid:
        state.user = None
        state.session_token = None
        state.browser_token = ""
        reset_chat()
        state.auth_notice = "ended"


def _finish(user, notice, remember=False):
    _logged_in(user)
    if remember:
        _remember_browser(user.id)
    st.session_state.auth_notice = notice
    st.session_state.auth_flow = None
    st.session_state.auth_open = False
    st.rerun()


# ------------------------------------------------------------ remember me --
#
# A random session key is kept in the browser's localStorage; the database
# keeps only its hash (auth.create_session). A tiny browser script saves or
# removes the key and sends the saved one back to Python. (Cookies set from
# the page don't reliably reach the server on Streamlit Cloud.)
#
# st.session_state.browser_token says what the browser should hold:
#   a key -> save it    "" -> remove it    None -> leave it alone

STORAGE_KEY = "shivai_session"

_BROWSER_LOGIN_JS = """
const KEY = "shivai_session";

export default function (component) {
    const { data, setStateValue } = component;
    const wanted = data ? data.store : null;
    let saved = null;
    try {
        if (typeof wanted === "string") {
            if (wanted) localStorage.setItem(KEY, wanted);
            else localStorage.removeItem(KEY);
        }
        saved = localStorage.getItem(KEY) || "";
    } catch (error) {
        saved = "";  // storage blocked (e.g. private window): stay a guest
    }
    // Remove the cookie an earlier version of ShivAI used
    document.cookie = KEY + "=; path=/; max-age=0; SameSite=Lax";
    // Tell Python only when the value changes (window lives for the whole page
    // load, so this also stops endless reruns)
    if (window.__shivaiSavedLogin !== saved) {
        window.__shivaiSavedLogin = saved;
        setStateValue("token", saved);
    }
}
"""

try:
    _browser_login = st.components.v2.component("shivai_browser_login", js=_BROWSER_LOGIN_JS)
except Exception:  # very old Streamlit without st.components.v2
    _browser_login = None


def _sync_browser():
    """Save/remove the key in the browser as requested; return the saved key."""
    if _browser_login is None:
        return None
    try:
        result = _browser_login(key="browser-login", height=0,
                                data={"store": st.session_state.get("browser_token")},
                                default={"token": None}, on_token_change=lambda: None)
        token = result.token
    except Exception:
        return None
    return token if isinstance(token, str) and token else None


def _remember_browser(user_id):
    db = database()
    if db is None:
        return
    token = auth.create_session(db, user_id)
    st.session_state.session_token = token
    st.session_state.browser_token = token


def restore_session(token):
    """Log in automatically with the browser's saved "remember me" key."""
    state = st.session_state
    if state.get("user") or not token or state.get("checked_token") == token:
        return
    db = database()
    if not db:
        return   # try again on the next run, when the database may be back
    try:
        user = auth.user_from_session(db, token)
    except Exception as error:
        database_failed(error)
        return
    state.checked_token = token  # look each key up only once
    if user:
        _logged_in(user)
        state.session_token = token
        state.browser_token = token
    else:
        state.browser_token = ""  # expired or ended elsewhere
        st.rerun()


def log_out(everywhere=False):
    state = st.session_state
    db = database()
    user = current_user()
    if db and user:
        try:
            if everywhere:
                auth.end_all_sessions(db, user["id"])
            elif state.get("session_token"):
                auth.end_session(db, state.session_token)
        except Exception as error:
            if everywhere:   # other devices would stay logged in: say so
                database_failed(error)
                st.error(DB_DOWN)
                return
            # this browser still logs out; its saved key is removed below
    state.user = None
    state.session_token = None
    state.browser_token = ""
    reset_chat()
    st.rerun()


def _go(flow, message=None, level="info"):
    """Move the window to another step (and show a message there)."""
    st.session_state.auth_flow = flow
    st.session_state.auth_message = (level, message) if message else None
    st.rerun()


def _close_window():
    st.session_state.auth_open = False
    st.session_state.auth_flow = None
    st.session_state.auth_message = None


def mask_email(email):
    """shiv.prasad@example.com -> s*********d@example.com"""
    if not email or "@" not in email:
        return email or ""
    name, domain = email.split("@", 1)
    hidden = name[0] + "*" * max(len(name) - 2, 1) + (name[-1] if len(name) > 1 else "")
    return f"{hidden}@{domain}"


def _send(db, mailer, user_id, purpose):
    """Send a code; returns (level, message) describing what happened."""
    try:
        code = auth.send_code(db, mailer, user_id, purpose)
    except (AuthError, EmailError) as error:
        return "error", str(error)
    if code:  # test mode only
        return "dev", code
    return "success", "We've sent you a new 6-digit code."


def _dev_code(mailer):
    """In test mode, the code that would have been emailed (else None)."""
    if getattr(mailer, "dev_mode", False) and mailer.outbox:
        match = re.search(r"\b(\d{6})\b", mailer.outbox[-1]["text"])
        return match.group(1) if match else None
    return None


def _show_message():
    message = st.session_state.get("auth_message")
    if not message:
        return
    level, text = message
    if level == "dev":
        st.info(f"🧪 **Test mode** (no email is sent). Your code is **{text}**.")
    else:
        getattr(st, level)(text)


def _verify_step(db, mailer, flow):
    st.markdown("### 📧 Check your email")
    st.markdown(f"We sent a 6-digit code to **{mask_email(flow['email'])}**. "
                f"It expires in {auth.CODE_MINUTES} minutes.")
    _show_message()
    with st.form("verify-form", border=False):
        code = st.text_input("Verification code", key="verify-code", max_chars=9,
                             placeholder="123456", autocomplete="one-time-code")
        if st.form_submit_button("Verify email", type="primary", width="stretch"):
            try:
                user = auth.verify_email(db, flow["user_id"], code)
            except AuthError as error:
                st.error(str(error))
            else:
                _finish(user, flow.get("notice", "signup"), flow.get("remember", False))
    c1, c2 = st.columns(2)
    if c1.button("Resend code", key="verify-resend", width="stretch"):
        level, text = _send(db, mailer, flow["user_id"], "verify")
        _go(flow, text, level)
    if c2.button("Back", key="verify-back", width="stretch"):
        _go(None)
    st.caption("Can't find it? Check your spam folder.")


def _add_email_step(db, mailer, flow):
    st.markdown("### 📧 Add your email")
    st.markdown("Your account was created before emails were required. Add your email "
                "address and we'll send you a code to verify it.")
    _show_message()
    with st.form("add-email-form", border=False):
        email = st.text_input("Email", key="add-email", autocomplete="email")
        if st.form_submit_button("Send code", type="primary", width="stretch"):
            try:
                email = auth.set_email(db, flow["user_id"], email)
            except AuthError as error:
                st.error(str(error))
            else:
                level, text = _send(db, mailer, flow["user_id"], "verify")
                _go({"step": "verify", "user_id": flow["user_id"], "email": email,
                     "notice": "login", "remember": flow.get("remember", False)}, text, level)
    if st.button("Back", key="add-email-back"):
        _go(None)


def _reset_step(db, mailer, flow):
    st.markdown("### 🔑 Reset your password")
    _show_message()
    with st.form("reset-form", border=False):
        code = st.text_input("Code from the email", key="reset-code", max_chars=9,
                             placeholder="123456", autocomplete="one-time-code")
        new = st.text_input("New password", type="password", key="reset-password",
                            help=PASSWORD_HELP, autocomplete="new-password")
        confirm = st.text_input("Confirm new password", type="password", key="reset-confirm",
                                autocomplete="new-password")
        st.caption(PASSWORD_HELP)
        remember = st.checkbox("Remember me for 30 days", value=True, key="reset-remember")
        if st.form_submit_button("Set new password", type="primary", width="stretch"):
            try:
                user = auth.reset_password(db, flow["identifier"], code, new, confirm)
            except AuthError as error:
                st.error(str(error))
            else:
                _finish(user, "reset", remember)
    c1, c2 = st.columns(2)
    if c1.button("Send a new code", key="reset-resend", width="stretch"):
        before = len(getattr(mailer, "outbox", []))
        sent = auth.request_password_reset(db, mailer, flow["identifier"])
        code = _dev_code(mailer) if len(getattr(mailer, "outbox", [])) > before else None
        _go(flow, code or sent, "dev" if code else "info")
    if c2.button("Back", key="reset-back", width="stretch"):
        _go(None)


def _login(db, mailer, identifier, password, remember=False):
    try:
        user = auth.log_in(db, identifier, password)
    except EmailNotVerified as pending:
        user = pending.user
        if not user.email:
            _go({"step": "add_email", "user_id": user.id, "remember": remember})
        level, text = _send(db, mailer, user.id, "verify")
        if level == "error" and "wait" in text:
            level, text = "info", "We sent you a code a moment ago. Check your email."
        _go({"step": "verify", "user_id": user.id, "email": user.email, "notice": "login",
             "remember": remember},
            text if level != "success" else "Please verify your email to finish logging in. "
                                            "We've sent you a 6-digit code.", level)
    except AuthError as error:
        st.error(str(error))
    else:
        _finish(user, "login", remember)


def _sign_up(db, mailer, username, email, password, confirm, remember=False):
    if not mailer.configured:
        st.error("Sign-up is unavailable until email is set up on this site.")
        return
    try:
        user = auth.sign_up(db, username, password, confirm, email)
    except AuthError as error:
        st.error(str(error))
        return
    level, text = _send(db, mailer, user.id, "verify")
    _go({"step": "verify", "user_id": user.id, "email": user.email, "notice": "signup",
         "remember": remember}, None if level == "success" else text, level)


def _forgot(db, mailer, identifier):
    if not mailer.configured:
        st.error("Password reset is unavailable until email is set up on this site.")
        return
    before = len(getattr(mailer, "outbox", []))
    try:
        sent = auth.request_password_reset(db, mailer, identifier)
    except AuthError as error:
        st.error(str(error))
        return
    code = _dev_code(mailer) if len(getattr(mailer, "outbox", [])) > before else None
    _go({"step": "reset", "identifier": identifier.strip()}, code or sent, "dev" if code else "info")


@st.dialog("Welcome to ShivAI 👋", on_dismiss=_close_window)
def auth_dialog():
    try:
        _auth_window()
    except Exception as error:   # the database failed mid-way (Rerun/Stop are not Exceptions)
        database_failed(error)
        st.error(DB_DOWN + " You can keep chatting as a guest.")


def _auth_window():
    db = database()
    if db is None:
        st.error("Accounts are unavailable right now (the database can't be reached). "
                 "You can keep chatting as a guest.")
        if st.session_state.get("database_error"):
            st.caption(f"Details: `{st.session_state.database_error}`")
        return

    mailer = get_mailer()
    flow = st.session_state.get("auth_flow")
    steps = {"verify": _verify_step, "add_email": _add_email_step, "reset": _reset_step}
    if flow and flow.get("step") in steps:
        steps[flow["step"]](db, mailer, flow)
        return

    st.caption("Log in to save your chats. You can also keep chatting as a guest.")
    _show_message()
    if not mailer.configured:
        st.warning("Email isn't set up on this site yet, so new accounts and password "
                   "resets are temporarily unavailable.")
    login_tab, signup_tab, forgot_tab = st.tabs(["🔐 Log in", "✨ Sign up", "🔑 Forgot password"])

    with login_tab:
        with st.form("login-form", border=False):
            identifier = st.text_input("Username or email", key="login-identifier",
                                       autocomplete="username")
            password = st.text_input("Password", type="password", key="login-password",
                                     autocomplete="current-password")
            remember = st.checkbox("Remember me for 30 days", value=True, key="login-remember",
                                   help="Stay logged in on this browser. Untick on shared computers.")
            if st.form_submit_button("Log in", type="primary", width="stretch"):
                _login(db, mailer, identifier, password, remember)

    with signup_tab:
        with st.form("signup-form", border=False):
            username = st.text_input("Username", key="signup-username", max_chars=20,
                                     help="3–20 characters: letters, numbers and _. Starts with a letter.",
                                     autocomplete="username")
            email = st.text_input("Email", key="signup-email", autocomplete="email",
                                  help="We'll send a 6-digit code to verify it. "
                                       "You can also log in with it.")
            new_password = st.text_input("Password", type="password", key="signup-password",
                                         help=PASSWORD_HELP, autocomplete="new-password")
            confirm = st.text_input("Confirm password", type="password", key="signup-confirm",
                                    autocomplete="new-password")
            st.caption(PASSWORD_HELP)
            remember = st.checkbox("Remember me for 30 days", value=True, key="signup-remember")
            if st.form_submit_button("Create account", type="primary", width="stretch"):
                _sign_up(db, mailer, username, email, new_password, confirm, remember)

    with forgot_tab:
        st.caption("Enter your username or email and we'll email you a code to set a new password.")
        with st.form("forgot-form", border=False):
            who = st.text_input("Username or email", key="forgot-identifier", autocomplete="username")
            if st.form_submit_button("Send reset code", type="primary", width="stretch"):
                _forgot(db, mailer, who)


# ---------------------------------------------------------------- sidebar --

def render_account_sidebar():
    """Account box at the top of the sidebar. Returns a slot for the chat list,
    which the app fills with render_chat_list() at the end of the page, after
    the newest message has been saved."""
    state = st.session_state
    restore_session(_sync_browser())
    _check_still_logged_in()
    user = current_user()

    notice = state.pop("auth_notice", None)
    if notice == "ended":
        st.toast("You were logged out because your password was changed or all "
                 "devices were logged out.", icon="🔒")
    if notice and user:
        messages = {
            "signup": f"Email verified. Welcome, {user['display_name']}! Your chats will be saved.",
            "login": f"Welcome back, {user['display_name']}! Your chats will be saved.",
            "reset": f"Password changed. You're logged in, {user['display_name']}.",
            "password": "Password updated. Other devices have been logged out.",
        }
        st.toast(messages.get(notice, messages["login"]), icon="✅")

    if not user:
        st.markdown("👤 **Guest**")
        if st.button("🔐  Log in / Sign up", width="stretch", key="open-auth"):
            state.auth_open = True
            state.auth_flow = None
            state.auth_message = None
        if state.get("auth_open"):
            auth_dialog()
        st.caption("Guests can chat freely. Log in to save your chats.")
        if state.get("database_error"):
            st.caption("⚠️ Accounts are unavailable right now.")
        return None

    c1, c2 = st.columns([3, 2])
    c1.markdown(f"👤 **{user['display_name']}**")
    if c2.button("Log out", key="logout", width="stretch"):
        log_out()

    chat_list_slot = st.container()
    _render_account_settings(user)
    return chat_list_slot


def render_chat_list(slot):
    """Fill the chat-list slot (see render_account_sidebar)."""
    user, db = current_user(), database()
    if slot is None or not user or not db:
        return
    state = st.session_state
    try:
        conversations = db.list_conversations(user["id"])
    except Exception as error:
        database_failed(error)
        slot.caption("⚠️ Your saved chats can't be loaded right now.")
        return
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
                try:
                    db.delete_conversation(user["id"], conversation["id"])
                except Exception as error:
                    database_failed(error)
                    st.toast(DB_DOWN, icon="⚠️")
                    continue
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
                    if db is None:
                        raise ConnectionError("no database")
                    auth.change_password(db, user["id"], current, new, confirm)
                except AuthError as error:
                    st.error(str(error))
                except Exception as error:
                    database_failed(error)
                    st.error(DB_DOWN)
                else:
                    # Other devices are logged out; this tab stays logged in and
                    # stays remembered (the rerun saves the new key in the browser)
                    state.logged_in_at = datetime.now(timezone.utc)
                    if state.get("session_token"):
                        _remember_browser(user["id"])
                    state.auth_notice = "password"
                    st.rerun()

        st.markdown("**Devices**")
        if st.button("🚪 Log out of all devices", key="logout-everywhere", width="stretch",
                     help="Ends every remembered login, including this one."):
            log_out(everywhere=True)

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
                        if db is None:
                            raise ConnectionError("no database")
                        auth.delete_account(db, user["id"], password)
                    except AuthError as error:
                        st.error(str(error))
                    except Exception as error:
                        database_failed(error)
                        st.error(DB_DOWN)
                    else:
                        state.user = None
                        state.session_token = None
                        state.browser_token = ""
                        reset_chat()
                        st.rerun()
