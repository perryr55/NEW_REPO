"""Append-only log of every tool call: what the agent did, when, and the outcome.

One JSON object per line in data/audit.jsonl (git-ignored). It records queries,
draft ids, recipients and decisions, never email bodies. Useful for the demo
("show me what the agent did today"), debugging, and later evaluation.
"""
import json
import time
from contextvars import ContextVar

from app.core import config

VIA: ContextVar[str | None] = ContextVar("audit_via", default=None)   # "dashboard" while serving the web UI


def log(tool: str, **fields) -> None:
    try:
        config.AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        entry = {"ts": int(time.time()), "tool": tool, **fields}
        if VIA.get():
            entry.setdefault("via", VIA.get())
        with open(config.AUDIT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass   # auditing must never break a tool call
