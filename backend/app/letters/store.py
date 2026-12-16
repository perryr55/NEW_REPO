"""Saved letters: every version, whether it passed the check, and the user's edits.

A letter written by the agent is saved only if check_letter passes on that
exact text. A version the user edited is always saved (their words are theirs),
its check is stored with it, and the differences from the agent's last version
are recorded as style edits. Files: Markdown, and Word for the "letter" format,
in config.LETTERS_DIR (inside backend/data by default, which git ignores).
"""
import json
import re
import time
from datetime import datetime
from pathlib import Path

from app.core import config
from app.letters import check as CK
from app.letters import style as ST


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text or "").strip("-")[:50] or "letter"


def latest(conn, opportunity_id: str, source: str | None = None):
    sql = "SELECT * FROM letters WHERE opportunity_id=?" + (" AND source=?" if source else "") + \
          " ORDER BY version DESC LIMIT 1"
    return conn.execute(sql, (opportunity_id, source) if source else (opportunity_id,)).fetchone()


def save(conn, pack: dict, letter: str, edited_by_user: bool = False, web_sources=None, embedder=None) -> dict:
    report = CK.check(conn, pack, letter, web_sources, embedder)
    oid = pack["opportunity"]["id"]
    if not edited_by_user and not report["ok"]:
        return {"ok": False, "error": "The letter does not pass check_letter; fix the errors first.",
                "errors": report["errors"]}
    text = report["clean_letter"]
    edits = []
    if edited_by_user:
        prev = latest(conn, oid, "agent")
        if prev is not None:
            edits = ST.record_edits(conn, prev["text_clean"], text)
    prev_any = latest(conn, oid)
    version = (prev_any["version"] + 1) if prev_any else 1
    with conn:
        conn.execute("INSERT INTO letters (opportunity_id, version, source, format, text_tagged, text_clean, check_ok, "
                     "report, pack_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (oid, version, "user_edit" if edited_by_user else "agent", pack["format"], letter, text,
                      int(report["ok"]), json.dumps({k: report[k] for k in ("errors", "warnings", "coverage", "stats")}),
                      pack["pack_hash"], int(time.time())))
    files = export(conn, pack, text, version)
    return {"ok": True, "version": version, "saved_as": "your edit" if edited_by_user else "agent draft",
            "files": files, "check_ok": report["ok"], "errors": report["errors"] if edited_by_user else [],
            "warnings": report["warnings"], "learned_edits": edits, "letter": text}


def export(conn, pack: dict, text: str, version: int) -> dict:
    opp = pack["opportunity"]
    name_row = conn.execute("SELECT value FROM profile_facts WHERE active=1 AND entity_type='candidate' AND field='name' "
                            "AND status IN ('source_matched','user_stated','user_confirmed') LIMIT 1").fetchone()
    email_row = conn.execute("SELECT value FROM profile_facts WHERE active=1 AND entity_type='candidate' AND field='email' "
                             "AND status IN ('source_matched','user_stated','user_confirmed') LIMIT 1").fetchone()
    name = json.loads(name_row[0]) if name_row else ""
    email = json.loads(email_row[0]) if email_row else ""
    folder = Path(config.LETTERS_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{_slug(opp['org'])}_{_slug(opp['title'])}_v{version}"
    md = folder / f"{stem}.md"
    md.write_text(text + "\n", encoding="utf-8")
    out = {"markdown": str(md)}
    if pack["format"] == "letter":
        from docx import Document
        from docx.shared import Pt

        doc = Document()
        style = doc.styles["Normal"]
        style.font.name, style.font.size = "Calibri", Pt(11)
        for line in (name, email, datetime.now().strftime("%d %B %Y"), "",
                     f"Hiring Team, {opp['org']}" if opp.get("org") else "Hiring Team",
                     f"Re: Application for {opp['title']}" if opp.get("title") else ""):
            doc.add_paragraph(line)
        for para in text.split("\n\n"):
            doc.add_paragraph(para.strip())
        path = folder / f"{stem}.docx"
        doc.save(path)
        out["word"] = str(path)
    return out


def history(conn, opportunity_id: str) -> list[dict]:
    return [{"version": r["version"], "source": r["source"], "check_ok": bool(r["check_ok"]),
             "created_at": r["created_at"], "words": len(r["text_clean"].split())}
            for r in conn.execute("SELECT * FROM letters WHERE opportunity_id=? ORDER BY version", (opportunity_id,))]