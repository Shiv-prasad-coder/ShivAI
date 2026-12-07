"""Send ShivAI's emails (verification and password-reset codes).

Configure in Streamlit secrets (or environment variables):

    SMTP_USER = "yourname@gmail.com"
    SMTP_PASSWORD = "abcd efgh ijkl mnop"   # a Google App Password, not your normal password
    # optional:
    SMTP_HOST = "smtp.gmail.com"
    SMTP_PORT = 587
    EMAIL_FROM_NAME = "ShivAI"

For trying things on your own PC without sending real email:

    EMAIL_DEV_MODE = true

Dev mode shows codes on screen instead of emailing them. Never turn it on for
the public site: anyone could then verify or reset any account.
"""

import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr


class EmailError(Exception):
    """An email couldn't be sent (message is safe to show)."""


def _setting(name, default=None):
    value = os.environ.get(name)
    if value is None:
        try:
            import streamlit as st
            value = st.secrets.get(name)
        except Exception:
            value = None
    return default if value in (None, "") else value


class Mailer:
    def __init__(self, host="smtp.gmail.com", port=587, user=None, password=None,
                 from_name="ShivAI", dev_mode=False):
        self.host, self.port = host, int(port)
        self.user, self.password = user, password
        self.from_name = from_name
        self.dev_mode = bool(dev_mode)
        self.outbox = []  # dev mode only: emails that would have been sent

    @classmethod
    def from_settings(cls):
        dev = str(_setting("EMAIL_DEV_MODE", "false")).strip().lower() in ("1", "true", "yes", "on")
        return cls(host=_setting("SMTP_HOST", "smtp.gmail.com"), port=_setting("SMTP_PORT", 587),
                   user=_setting("SMTP_USER"), password=_setting("SMTP_PASSWORD"),
                   from_name=_setting("EMAIL_FROM_NAME", "ShivAI"), dev_mode=dev)

    @property
    def configured(self):
        return self.dev_mode or bool(self.user and self.password)

    def send(self, to, subject, text, html=None):
        if self.dev_mode:
            self.outbox.append({"to": to, "subject": subject, "text": text, "html": html})
            return
        if not self.configured:
            raise EmailError("Email sending isn't set up yet.")

        message = EmailMessage()
        message["From"] = formataddr((self.from_name, self.user))
        message["To"] = to
        message["Subject"] = subject
        message.set_content(text)
        if html:
            message.add_alternative(html, subtype="html")

        try:
            with smtplib.SMTP(self.host, self.port, timeout=20) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                smtp.login(self.user, self.password.replace(" ", ""))
                smtp.send_message(message)
        except smtplib.SMTPAuthenticationError as error:
            raise EmailError("The email account's login was rejected. Check SMTP_USER and "
                             "SMTP_PASSWORD (use a Google App Password).") from error
        except smtplib.SMTPRecipientsRefused as error:
            raise EmailError("That email address was rejected. Please check it.") from error
        except (smtplib.SMTPException, OSError) as error:
            raise EmailError("Couldn't send the email right now. Please try again in a minute.") from error


def code_email(code, purpose, minutes):
    """(subject, text, html) for a verification or password-reset code."""
    if purpose == "reset":
        subject = f"{code} is your ShivAI password reset code"
        intro = "Someone (hopefully you) asked to reset your ShivAI password."
        ignore = "If you didn't ask for this, ignore this email. Your password won't change."
    else:
        subject = f"{code} is your ShivAI verification code"
        intro = "Welcome to ShivAI! Use this code to verify your email address."
        ignore = "If you didn't create a ShivAI account, you can ignore this email."

    text = (f"{intro}\n\nYour code: {code}\n\nIt expires in {minutes} minutes. "
            f"Never share it with anyone.\n\n{ignore}\n\n— ShivAI")
    html = f"""\
<div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;padding:24px;
            border:1px solid #e5e7eb;border-radius:16px">
  <h2 style="margin:0 0 8px;color:#7c3aed">🤖 ShivAI</h2>
  <p style="color:#374151">{intro}</p>
  <p style="font-size:34px;letter-spacing:8px;font-weight:bold;text-align:center;
            background:#f5f3ff;border-radius:12px;padding:16px;margin:20px 0">{code}</p>
  <p style="color:#6b7280;font-size:14px">This code expires in {minutes} minutes.
     Never share it with anyone.</p>
  <p style="color:#9ca3af;font-size:12px">{ignore}</p>
</div>"""
    return subject, text, html


_shared = None


def get_mailer():
    global _shared
    if _shared is None:
        _shared = Mailer.from_settings()
    return _shared
