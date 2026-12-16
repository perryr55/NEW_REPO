"""Forwarded messages: where a block of text really comes from, and when.

A forwarded email arrives today but says what was true when it was first sent.
Without this, "Applications close tomorrow" in a mail forwarded a week later is
read as tomorrow from today, and a forwarded copy of an old announcement looks
like news that overrides a later extension. Each block of text gets an
effective time (the original Date: header) and the original sender.
Handles Gmail ("---------- Forwarded message ---------") and Apple Mail
("Begin forwarded message:") formats, including forwards of forwards.
"""
import re
from dataclasses import dataclass
from email.utils import parseaddr

import dateparser

from app.core import config

FORWARD_MARKER = re.compile(r"^\s*(?:-{3,}\s*Forwarded message\s*-{3,}|Begin forwarded message:)\s*$",
                            re.I | re.M)
_HEADER = re.compile(r"^\s*(From|Date|Sent|Subject|To|Cc):\s*(.*)$", re.I)


@dataclass
class Segment:
    text: str
    effective_ts: int
    forwarded: bool
    original_from: str | None = None      # address of the original sender, if forwarded


def _parse_date(value: str) -> int | None:
    dt = dateparser.parse(value, languages=["en"],
                          settings={"DATE_ORDER": "DMY", "PREFER_LOCALE_DATE_ORDER": False,
                                    "TIMEZONE": config.DISPLAY_TZ, "RETURN_AS_TIMEZONE_AWARE": True})
    return int(dt.timestamp()) if dt else None


def split_forwarded(text: str, received_ts: int) -> list[Segment]:
    parts = FORWARD_MARKER.split(text)
    segments = [Segment(parts[0], received_ts, False)] if parts[0].strip() else []
    for block in parts[1:]:
        lines = block.strip("\n").splitlines()
        headers, i = {}, 0
        while i < len(lines) and (not lines[i].strip() or _HEADER.match(lines[i])):
            m = _HEADER.match(lines[i])
            if m:
                headers[m.group(1).lower()] = m.group(2).strip()
            i += 1
        when = _parse_date(headers.get("date") or headers.get("sent") or "") or received_ts
        sender = parseaddr(headers.get("from", ""))[1].lower() or None
        body = "\n".join(lines[i:])
        if body.strip():
            segments.append(Segment(body, min(when, received_ts), True, sender))
    return segments or [Segment(text, received_ts, False)]