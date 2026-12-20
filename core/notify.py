"""Delivers the PDF to Telegram and/or email — whichever secrets you set.

Weekly-digest mode (digest_config.yaml → engine_messages: weekly_digest_only):
scheduled engine runs stay silent and everything is summarised once a week by
digest_run.py. Messages still go out when:
  - the caller passes force=True (setup checks, the weekly digest itself), or
  - the run was started by hand (workflows set SCARA_DELIVER=true for those).
"""
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path

import requests
import yaml

_CFG = Path(__file__).resolve().parent.parent / "digest_config.yaml"


def quiet(force=False):
    """True when this message should be held back for the weekly digest."""
    if force or os.environ.get("SCARA_DELIVER", "").strip().lower() == "true":
        return False
    try:
        mode = (yaml.safe_load(_CFG.read_text(encoding="utf-8")) or {}).get("engine_messages", "weekly_digest_only")
    except FileNotFoundError:
        return False
    return str(mode).strip().lower() != "always"


def send(pdf_path, caption, force=False):
    if quiet(force):
        print("[notify] weekly-digest mode — not sent (it will be summarised in the weekly digest).")
        return []
    sent = []
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if tok and chat:
        with open(pdf_path, "rb") as f:
            r = requests.post(f"https://api.telegram.org/bot{tok}/sendDocument",
                              data={"chat_id": chat, "caption": caption[:1000]},
                              files={"document": (os.path.basename(pdf_path), f, "application/pdf")}, timeout=60)
        print("[notify] telegram:", "ok" if r.ok else f"failed ({r.status_code})")
        sent.append("telegram" if r.ok else "telegram-failed")
    user, pw, to = (os.environ.get("EMAIL_USER"), os.environ.get("EMAIL_APP_PASSWORD"),
                    os.environ.get("EMAIL_TO") or os.environ.get("EMAIL_USER"))
    if user and pw:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = caption.split("\n")[0], user, to
        msg.set_content(caption)
        with open(pdf_path, "rb") as f:
            msg.add_attachment(f.read(), maintype="application", subtype="pdf",
                               filename=os.path.basename(pdf_path))
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as smtp:
            smtp.login(user, pw)
            smtp.send_message(msg)
        print("[notify] email: ok")
        sent.append("email")
    if not sent:
        print("[notify] No TELEGRAM_* or EMAIL_* secrets set — report built but not delivered.")
    return sent


def ping(text, force=False):
    if quiet(force):
        print("[notify] weekly-digest mode — message held for the weekly digest.")
        return False
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if tok and chat:
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                          data={"chat_id": chat, "text": text}, timeout=30)
        return r.ok
    return False
