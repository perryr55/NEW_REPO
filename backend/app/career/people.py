"""Contacts, the answer bank and outreach packs.

Contacts come only from the user's own mail (people they wrote to or who
wrote to them personally), a CSV the user exported themselves (for example
LinkedIn's "Connections.csv" from Settings > Data privacy > Get a copy), or an
address the user typed. No scraping, and an address is never guessed."""
import csv
import json
import re
import time
from email.utils import getaddresses
from pathlib import Path

from rapidfuzz import fuzz

from app.core import config
from app.opportunities.sources import board_of, domain_root
from app.retrieval.temporal import fmt

EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me", "protonmail.com",
             "rediffmail.com", "live.com", "yahoo.co.in"}
_NOREPLY = re.compile(r"no-?reply|donotreply|notifications?@|mailer|bounce|newsletter|alerts?@", re.I)


def _org(addr: str) -> str | None:
    dom = addr.split("@")[-1].lower()
    return None if dom in FREE_MAIL else domain_root(addr)


def _me(conn) -> set[str]:
    return {r[0].lower() for r in conn.execute("SELECT DISTINCT sender_email FROM messages WHERE is_sent=1 "
                                               "AND sender_email IS NOT NULL")}


def from_mail(conn) -> dict[str, dict]:
    me = _me(conn)
    people: dict[str, dict] = {}

    def bump(addr, name, ts, sent):
        a = (addr or "").lower().strip()
        if not EMAIL.match(a) or a in me or _NOREPLY.search(a) or board_of(a):
            return
        p = people.setdefault(a, {"email": a, "name": None, "org": _org(a), "sent": 0, "received": 0, "last_ts": 0,
                                  "source": "mail"})
        p["name"] = p["name"] or (name.strip().strip('"') if name and "@" not in name else None)
        p["sent" if sent else "received"] += 1
        p["last_ts"] = max(p["last_ts"], ts)

    for r in conn.execute("SELECT sender, sender_email, internal_ts FROM messages WHERE is_sent=0 AND is_bulk=0"):
        name = (r["sender"] or "").split("<")[0]
        bump(r["sender_email"], name, r["internal_ts"], False)
    for r in conn.execute("SELECT to_addrs, cc_addrs, internal_ts FROM messages WHERE is_sent=1"):
        for name, addr in getaddresses([r["to_addrs"] or "", r["cc_addrs"] or ""]):
            bump(addr, name, r["internal_ts"], True)
    return people


def contacts(conn, query: str = "", limit: int = 50) -> list[dict]:
    people = from_mail(conn)
    for r in conn.execute("SELECT * FROM contacts"):
        p = people.setdefault(r["email"], {"email": r["email"], "name": None, "org": _org(r["email"]), "sent": 0,
                                           "received": 0, "last_ts": 0, "source": r["source"]})
        p.update({k: r[k] for k in ("name", "org", "role", "note") if r[k]})
        p["source"] = p["source"] if p["source"] == "mail" else r["source"]
        p.setdefault("saved_as", r["source"])
    out = []
    for p in people.values():
        if p["source"] == "mail" and p["sent"] == 0 and p["received"] < 2:
            continue                              # one unsolicited email is not a relationship
        p["relationship"] = "two-way" if p["sent"] and p["received"] else "you wrote" if p["sent"] else \
            "they wrote" if p["received"] else "saved"
        p["last_contact"] = fmt(p["last_ts"]) if p["last_ts"] else None
        out.append(p)
    if query:
        q = query.lower()
        out = [p for p in out if max(fuzz.partial_ratio(q, (p.get(k) or "").lower()) for k in ("name", "email", "org", "role")) >= 80]
    out.sort(key=lambda p: (-(p["sent"] + p["received"]), -p["last_ts"]))
    return out[:limit]


def known_address(conn, email: str) -> bool:
    e = email.lower().strip()
    return bool(conn.execute("SELECT 1 FROM contacts WHERE email=?", (e,)).fetchone() or e in from_mail(conn))


def person(conn, email: str) -> dict:
    e = email.lower().strip()
    threads = [dict(r) for r in conn.execute(
        "SELECT thread_id, subject, MAX(internal_ts) AS ts, SUM(is_sent) AS yours, COUNT(*) AS n FROM messages "
        "WHERE lower(sender_email)=? OR lower(to_addrs) LIKE ? OR lower(cc_addrs) LIKE ? GROUP BY thread_id "
        "ORDER BY ts DESC LIMIT 8", (e, f"%{e}%", f"%{e}%"))]
    for t in threads:
        t["last"] = fmt(t.pop("ts"))
    saved = conn.execute("SELECT * FROM contacts WHERE email=?", (e,)).fetchone()
    return {"email": e, "saved": dict(saved) if saved else None, "threads": threads}


def add(conn, email: str, name: str = "", org: str = "", role: str = "", note: str = "", source: str = "user") -> dict:
    e = (email or "").strip().lower()
    if not EMAIL.match(e):
        return {"ok": False, "error": "That is not a valid email address."}
    conn.execute("INSERT INTO contacts (email, name, org, role, source, note, added_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT(email) DO UPDATE SET name=COALESCE(NULLIF(excluded.name,''), name), "
                 "org=COALESCE(NULLIF(excluded.org,''), org), role=COALESCE(NULLIF(excluded.role,''), role), "
                 "note=COALESCE(NULLIF(excluded.note,''), note)",
                 (e, name.strip()[:120], org.strip()[:120], role.strip()[:120], source, note.strip()[:300], int(time.time())))
    return {"ok": True, "email": e}


_COLS = {"name": ("name", "full name"), "first": ("first name",), "last": ("last name",),
         "email": ("email", "email address", "e-mail"), "org": ("org", "company", "organisation", "organization"),
         "role": ("role", "title", "position", "job title"), "note": ("note", "notes")}


def import_csv(conn, path: str) -> dict:
    p = Path(path).expanduser().resolve()
    if p.suffix.lower() != ".csv":
        return {"ok": False, "error": "Give a .csv file."}
    if not any(p.is_relative_to(d.resolve()) for d in config.CV_ALLOWED_DIRS if d.exists()):
        return {"ok": False, "error": f"Put the file in one of: {', '.join(str(d) for d in config.CV_ALLOWED_DIRS)}"}
    if not p.exists():
        return {"ok": False, "error": f"No file at {p}."}
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines[:10]) if "email" in ln.lower() or "first name" in ln.lower()), 0)
    reader = csv.DictReader(lines[start:])
    cols = {}
    for key, names in _COLS.items():
        cols[key] = next((h for h in reader.fieldnames or [] if h and h.strip().lower() in names), None)
    if not cols["email"]:
        return {"ok": False, "error": "No email column found. LinkedIn exports leave email empty for most "
                                      "connections; those rows are skipped, never guessed."}
    added, skipped = 0, 0
    for i, row in enumerate(reader):
        if i >= 3000:
            break
        email = (row.get(cols["email"]) or "").strip()
        name = (row.get(cols["name"]) if cols["name"] else
                " ".join(filter(None, [row.get(cols["first"] or "", ""), row.get(cols["last"] or "", "")]))) or ""
        if not EMAIL.match(email):
            skipped += 1
            continue
        add(conn, email, name, row.get(cols["org"] or "", "") or "", row.get(cols["role"] or "", "") or "",
            row.get(cols["note"] or "", "") or "", source="csv")
        added += 1
    conn.commit()
    return {"ok": True, "added_or_updated": added, "skipped_without_email": skipped}


# ---------------- answer bank ----------------

def save_answer(conn, question: str, answer: str, tags: list[str] | None = None, answer_id: int | None = None) -> dict:
    q, a = (question or "").strip(), (answer or "").strip()
    if len(q) < 5 or len(a) < 10:
        return {"ok": False, "error": "Give the question and your full answer."}
    now = int(time.time())
    if answer_id:
        n = conn.execute("UPDATE answer_bank SET question=?, answer=?, tags=?, updated_at=? WHERE id=?",
                         (q, a[:5000], json.dumps(tags or []), now, answer_id)).rowcount
        conn.commit()
        return {"ok": bool(n), "id": answer_id} if n else {"ok": False, "error": "Unknown answer id."}
    cur = conn.execute("INSERT INTO answer_bank (question, answer, tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                       (q, a[:5000], json.dumps(tags or []), now, now))
    conn.commit()
    return {"ok": True, "id": cur.lastrowid}


def find_answers(conn, question: str, k: int = 3, min_score: int = 55, mark_used: bool = False) -> list[dict]:
    rows = conn.execute("SELECT * FROM answer_bank").fetchall()
    scored = sorted(((fuzz.token_set_ratio(question.lower(), r["question"].lower()), r) for r in rows),
                    key=lambda x: -x[0])
    out = [{"id": r["id"], "question": r["question"], "answer": r["answer"], "tags": json.loads(r["tags"]),
            "match": s, "updated": fmt(r["updated_at"])} for s, r in scored[:k] if s >= min_score]
    if mark_used and out:
        conn.executemany("UPDATE answer_bank SET uses=uses+1 WHERE id=?", [(o["id"],) for o in out])
        conn.commit()
    return out


def list_answers(conn) -> list[dict]:
    return [{"id": r["id"], "question": r["question"], "answer": r["answer"][:300], "tags": json.loads(r["tags"]),
             "uses": r["uses"], "updated": fmt(r["updated_at"])}
            for r in conn.execute("SELECT * FROM answer_bank ORDER BY updated_at DESC")]


def delete_answer(conn, answer_id: int) -> dict:
    n = conn.execute("DELETE FROM answer_bank WHERE id=?", (answer_id,)).rowcount
    conn.commit()
    return {"ok": bool(n)}


# ---------------- outreach ----------------

KINDS = ("research_enquiry", "guidance_request", "referral_request", "follow_up", "thank_you")


def enquiries_this_week(conn, now: float) -> list[int]:
    return [r[0] for r in conn.execute("SELECT created_at FROM outreach WHERE kind='research_enquiry' AND created_at>=? "
                                       "ORDER BY created_at", (int(now - 7 * 86400),))]


def record(conn, kind: str, to_email: str, scholar_id: str | None, opportunity_id: str | None, now: float) -> None:
    conn.execute("INSERT INTO outreach (kind, to_email, scholar_id, opportunity_id, created_at) VALUES (?, ?, ?, ?, ?)",
                 (kind, to_email, scholar_id, opportunity_id, int(now)))
    conn.commit()
