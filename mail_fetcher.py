"""Email fetcher — IMAP polling for transaction emails."""
import email
import imaplib
import os
import re
from email.header import decode_header
from email.message import Message


def connect(account: dict) -> imaplib.IMAP4_SSL:
    """Connect + authenticate using credentials from env var."""
    token_env = account["token_env_var"]
    token = os.environ.get(token_env)
    if not token:
        raise RuntimeError(f"Env var {token_env} not set — cannot authenticate {account['email']}")

    mail = imaplib.IMAP4_SSL(account["imap_server"], account["imap_port"])
    mail.login(account["user"], token)
    return mail


def decode_mime_header(raw: str) -> str:
    parts = decode_header(raw)
    decoded = []
    for part, charset in parts:
        if isinstance(part, bytes):
            decoded.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(part)
    return " ".join(decoded)


def get_text_body(msg: Message) -> str:
    """Extract plain-text body from a multipart or single-part email."""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        return ""
    payload = msg.get_payload(decode=True)
    if payload:
        return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return ""


def fetch_new_emails(account: dict, mailbox: str = "INBOX") -> list[dict]:
    """Fetch unseen emails from sender_filter. Returns list of {uid, body, from}."""
    mail = connect(account)
    try:
        mail.select(mailbox)
        sender_filter = account.get("sender_filter")

        if sender_filter:
            status, data = mail.search(None, f'(UNSEEN FROM "{sender_filter}")')
        else:
            status, data = mail.search(None, "UNSEEN")

        if status != "OK":
            return []

        uids = data[0].split()
        results = []

        for uid in uids:
            uid_str = uid.decode()
            status, msg_data = mail.fetch(uid, "(RFC822)")
            if status != "OK":
                continue

            raw = msg_data[0][1]
            msg = email.message_from_bytes(raw)
            body = get_text_body(msg)
            from_header = decode_mime_header(msg.get("From", ""))

            results.append({
                "uid": uid_str,
                "body": body,
                "from": from_header,
            })

        return results
    finally:
        mail.logout()
