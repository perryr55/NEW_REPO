"""Turn a Gmail API message (format='full') into a message row, its search
chunks, its links and its attachment list.

Two versions of the text are kept:
  body_raw    what the reader sees: visible text with quoted replies and full
              URLs intact (invisible characters removed). Used to display the
              email and to verify that quoted evidence really appears in it.
  body_clean  what is searched: quoted replies removed, URLs shortened to
              "[link: domain]", whitespace tidied, length capped. Chunks come
              from this.
"""
import base64
import json
import re
from datetime import datetime, timezone
from email.utils import getaddresses, parseaddr

from app.core import config
from app.ingestion import links as L
from app.ingestion.chunking import chunk_text
from app.ingestion.html_text import extract_html
from app.ingestion.safety import assess, strip_invisible

_AUTOMATED_LABELS = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS", "CATEGORY_UPDATES"}
_NOREPLY = re.compile(r"(no-?reply|do-?not-?reply|notifications?|mailer-daemon|alerts?)@", re.I)

_REPLY_MARKERS = [
    re.compile(r"^On .{5,200}wrote:\s*$"),                   # Gmail / Apple Mail
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}", re.I),  # Outlook
]


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")


def _walk(part: dict, plain: list[str], html: list[str], attachments: list[dict]) -> None:
    body = part.get("body", {})
    if part.get("filename"):
        if body.get("attachmentId"):
            attachments.append({
                "attachment_id": body["attachmentId"],
                "filename": part["filename"],
                "mime_type": part.get("mimeType", ""),
                "size": int(body.get("size", 0)),
            })
        return
    mime = part.get("mimeType", "")
    data = body.get("data")
    if data and mime == "text/plain":
        plain.append(_decode(data))
    elif data and mime == "text/html":
        html.append(_decode(data))
    for child in part.get("parts", []) or []:
        _walk(child, plain, html, attachments)


def strip_quoted(text: str) -> str:
    """Drop the quoted earlier messages under a reply, so each email holds only
    what is new in it. The earlier messages are already their own rows."""
    kept = []
    for line in text.splitlines():
        if any(m.match(line.strip()) for m in _REPLY_MARKERS):
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line.rstrip())
    return "\n".join(kept)


def tidy(text: str) -> str:
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def email_header(subject: str, sender: str, ts: int) -> str:
    """Contextual header: subject, sender and date travel with every chunk, so a
    search for "Priya's deadline" matches even if the body never says "Priya"."""
    day = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")
    return f"Subject: {subject}\nFrom: {sender}\nDate: {day}"


def bulk_signals(headers: dict, labels: list[str], sender_email: str) -> tuple[bool, str | None]:
    """Is this automated / mass mail rather than written to you by a person?
    Mailing-list headers, Gmail's own category labels and no-reply senders."""
    unsubscribe = headers.get("list-unsubscribe")
    precedence = headers.get("precedence", "").lower()
    auto = headers.get("auto-submitted", "no").lower()
    bulk = bool(
        unsubscribe or headers.get("list-id")
        or precedence in ("bulk", "list", "junk")
        or auto not in ("", "no")
        or _AUTOMATED_LABELS & set(labels)
        or _NOREPLY.search(sender_email or "")
    )
    first_link = None
    if unsubscribe:
        m = re.search(r"<([^>]+)>", unsubscribe)
        first_link = m.group(1) if m else unsubscribe.strip()
    return bulk, first_link

def parse_message(msg: dict) -> dict:
    """Returns {"message", "chunks", "links", "attachments"}."""
    payload = msg.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    name, email = parseaddr(headers.get("from", ""))
    to_list = [a.lower() for _, a in getaddresses([headers.get("to", "")]) if a]
    cc_list = [a.lower() for _, a in getaddresses([headers.get("cc", "")]) if a]
    labels = msg.get("labelIds", [])
    ts = int(msg.get("internalDate", "0")) // 1000
    subject, _ = strip_invisible(headers.get("subject", "").strip())
    subject = subject or "(no subject)"
    sender = f"{name} <{email}>" if name else email

    plain, html_parts, attachments = [], [], []
    _walk(payload, plain, html_parts, attachments)

    html = extract_html("\n".join(html_parts)) if html_parts else \
        {"visible": "", "hidden": "", "links": [], "unsafe_links": 0}
    plain_text = "\n".join(plain).replace("\r\n", "\n")
    source = plain_text if plain_text.strip() else html["visible"]

    raw, invisible = strip_invisible(source)
    raw = tidy(raw)[: config.RAW_BODY_CHARS] or msg.get("snippet", "")
    links = L.dedupe(html["links"] if html_parts else L.links_from_plain(raw))

    clean = tidy(L.replace_urls_with_domains(strip_quoted(raw)))[: config.MAX_BODY_CHARS]
    clean = clean or subject

    hidden, _ = strip_invisible(html["hidden"])
    risk = assess(visible=f"{subject}\n{raw}", hidden=hidden, invisible_chars=invisible,
                  unsafe_links=html["unsafe_links"],
                  suspicious_links=sum(link["suspicious"] for link in links))

    is_bulk, unsubscribe = bulk_signals(headers, labels, email.lower())

    header = email_header(subject, sender, ts)
    chunks = [
        {
            "id": f"{msg['id']}:email:{i}",
            "message_id": msg["id"],
            "thread_id": msg["threadId"],
            "internal_ts": ts,
            "kind": "email",
            "source_name": None,
            "position": i,
            "header": header,
            "content": text,
        }
        for i, text in enumerate(chunk_text(clean))
    ]

    message = {
        "id": msg["id"],
        "thread_id": msg["threadId"],
        "rfc822_id": headers.get("message-id", "").strip(),
        "internal_ts": ts,
        "sender": sender,
        "sender_email": email.lower(),
        "recipients": ", ".join(to_list + cc_list),
        "to_addrs": ", ".join(to_list),
        "cc_addrs": ", ".join(cc_list),
        "is_bulk": int(is_bulk),
        "list_unsubscribe": unsubscribe,
        "subject": subject,
        "snippet": msg.get("snippet", ""),
        "body_raw": raw,
        "body_clean": clean,
        "labels": ",".join(labels),
        "is_sent": int("SENT" in labels),
        "is_unread": int("UNREAD" in labels),
        "risk_level": risk["level"],
        "risk_detail": json.dumps(risk),
    }
    blocks = html.get("blocks", []) if (html_parts and is_bulk) else []
    return {"message": message, "chunks": chunks, "links": links, "attachments": attachments, "blocks": blocks}