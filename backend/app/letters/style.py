"""How the user writes, measured from their own sent mail and their edits.

A style card holds what can be measured and checked (sentence length,
contractions, British or American spelling, greeting and sign-off, phrases they
reuse) plus two or three excerpts of their own formal emails, chosen by
similarity to what is being written (retrieval for tone, not for facts). Edits
the user makes to letters are kept as replacements ("passionate about" ->
"keen on") and become part of the card, so the next letter avoids them.

What it is not: a model of the user. A handful of numbers and examples gives the
writer something to match and the checker something to test.
"""
import re
import statistics
import time
from collections import Counter
from difflib import SequenceMatcher

import numpy as np

from app.ingestion.text_utils import sentences

MIN_EMAILS = 5
_GREETING = re.compile(r"^(dear|respected|hi|hello|hey|greetings|good (?:morning|afternoon|evening))\b[^\n]{0,40}$", re.I)
_SIGNOFF = re.compile(r"^(thanks and regards|thanks & regards|warm regards|kind regards|best regards|regards|"
                      r"yours sincerely|yours faithfully|sincerely|best wishes|best|thanks|thank you|cheers)\b[,.!]?\s*$", re.I)
_CONTRACTION = re.compile(r"\b\w+(?:n't|'re|'ve|'ll|'m|'d)\b|\b(?:it's|that's|there's|let's|what's|here's)\b", re.I)
_FORMAL_SUBJECT = re.compile(r"\b(application|internship|position|opportunit\w+|request|query|regarding|interview|"
                             r"research|project|role|candidature)\b", re.I)
_FORMAL_GREETING = re.compile(r"^(dear|respected|good (?:morning|afternoon|evening))\b", re.I)
_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_STEMS = ["organi", "optimi", "priori", "reali", "recogni", "utili", "visuali", "summari", "minimi", "maximi",
          "speciali", "standardi", "categori", "emphasi", "customi", "finali", "normali", "tokeni", "characteri",
          "generali", "apologi", "authori", "memori", "moderni", "monetis", "digiti", "familiari", "initiali"]
_PAIRS = {"analyse": "analyze", "analysed": "analyzed", "analysing": "analyzing", "modelling": "modeling",
          "modelled": "modeled", "colour": "color", "behaviour": "behavior", "centre": "center", "favourite": "favorite",
          "labour": "labor", "travelled": "traveled", "travelling": "traveling", "defence": "defense",
          "catalogue": "catalog", "honour": "honor", "endeavour": "endeavor", "labelled": "labeled",
          "cancelled": "canceled", "fulfil": "fulfill", "enrolment": "enrollment", "programme": "program"}
_AM_TO_BR = {v: k for k, v in _PAIRS.items() if k != "programme"}
_STOP = set("the a an and or of to in on for with at by from is are was were be been it this that as i we you my our "
            "your me us will would can could should have has had do did not but so if then than also any all".split())


def _body_lines(text: str) -> tuple[str | None, str | None, list[str]]:
    lines = [ln.strip() for ln in text.strip().splitlines()]
    lines = [ln for ln in lines if ln]
    greeting = signoff = None
    if lines and _GREETING.match(lines[0]) and len(lines[0].split()) <= 7:
        greeting = lines.pop(0)
    for i in range(len(lines) - 1, max(-1, len(lines) - 6), -1):
        if _SIGNOFF.match(lines[i]):
            signoff = lines[i]
            lines = lines[:i]
            break
    return greeting, signoff, lines


def _shape(greeting: str | None) -> str | None:
    if not greeting:
        return None
    g = greeting.rstrip(",")
    first = g.split()[0].capitalize()
    if re.search(r"\b(sir|ma'?am|madam)\b", g, re.I):
        return f"{first} Sir/Ma'am,"
    if re.search(r"\b(team|committee)\b", g, re.I):
        return f"{first} Hiring Team,"
    if re.search(r"\b(prof|professor|dr)\b", g, re.I):
        return f"{first} Prof. <surname>,"
    return f"{first} <name>,"


def spelling_of(text: str) -> Counter:
    low = text.lower()
    c = Counter()
    for w in re.findall(r"[a-z]+", low):
        if w in _PAIRS:
            c["british"] += 1
        elif w in _AM_TO_BR:
            c["american"] += 1
        elif any(w.startswith(s) for s in _STEMS):
            rest = w[len(next(s for s in _STEMS if w.startswith(s))):]
            if rest[:1] == "s":
                c["british"] += 1
            elif rest[:1] == "z":
                c["american"] += 1
    return c


def british_form(word: str) -> str | None:
    w = word.lower()
    if w in _AM_TO_BR:
        return _AM_TO_BR[w]
    for s in _STEMS:
        if w.startswith(s) and w[len(s):len(s) + 1] == "z":
            return s + "s" + w[len(s) + 1:]
    return None


def american_form(word: str) -> str | None:
    w = word.lower()
    if w in _PAIRS and w != "programme":
        return _PAIRS[w]
    for s in _STEMS:
        if w.startswith(s) and w[len(s):len(s) + 1] == "s":
            return s + "z" + w[len(s) + 1:]
    return None


def sent_emails(conn) -> list[dict]:
    rows = conn.execute("SELECT id, subject, body_clean, to_addrs FROM messages WHERE is_sent=1 AND is_bulk=0 "
                        "ORDER BY internal_ts DESC LIMIT 400").fetchall()
    out = []
    for r in rows:
        if re.match(r"^\s*(fwd?|fw)\s*:", r["subject"] or "", re.I):
            continue
        greeting, signoff, lines = _body_lines(r["body_clean"] or "")
        body = "\n".join(lines)
        words = len(body.split())
        if words < 12:
            continue
        formal = bool((greeting and _FORMAL_GREETING.match(greeting)) or _FORMAL_SUBJECT.search(r["subject"] or "")
                      or re.search(r"\.(ac|edu)\b", r["to_addrs"] or ""))
        out.append({"id": r["id"], "subject": r["subject"], "greeting": greeting, "signoff": signoff, "body": body,
                    "words": words, "formal": formal})
    return out


def learned_edits(conn, limit: int = 8) -> list[dict]:
    return [{"you_replaced": r["old"], "with": r["new"], "times": r["count"]} for r in conn.execute(
        "SELECT old, new, count FROM letter_edits ORDER BY count DESC, last_at DESC LIMIT ?", (limit,))]


def record_edits(conn, before: str, after: str) -> list[dict]:
    """Word-level differences between the agent's letter and the user's version.
    Short replacements and deletions are kept; long rewrites are content, not style."""
    a, b = before.split(), after.split()
    found = []
    for op, i1, i2, j1, j2 in SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op not in ("replace", "delete") or not 0 < i2 - i1 <= 6 or j2 - j1 > 8:
            continue
        old = " ".join(a[i1:i2]).strip(".,;:!?").lower()
        new = " ".join(b[j1:j2]).strip(".,;:!?").lower()
        if not old or old == new or re.fullmatch(r"[\d.,%₹$]+", old):
            continue
        found.append({"old": old, "new": new})
    now = int(time.time())
    with conn:
        for f in found:
            conn.execute("INSERT INTO letter_edits (old, new, count, last_at) VALUES (?, ?, 1, ?) "
                         "ON CONFLICT(old, new) DO UPDATE SET count=count+1, last_at=excluded.last_at",
                         (f["old"], f["new"], now))
    return found


def _phrases(bodies: list[str], k: int = 8) -> list[str]:
    seen = Counter()
    for body in bodies:
        toks = re.findall(r"[A-Za-z']+", body)
        grams = set()
        for n in (2, 3):
            for i in range(len(toks) - n + 1):
                g = toks[i:i + n]
                if any(t[0].isupper() for t in g[1:]) or all(t.lower() in _STOP for t in g):
                    continue
                if g[0].lower() in _STOP and g[-1].lower() in _STOP:
                    continue
                grams.add(" ".join(t.lower() for t in g))
        seen.update(grams)
    common = [g for g, c in seen.most_common(60) if c >= 3]
    out = []
    for g in common:
        if not any(g in o or o in g for o in out):
            out.append(g)
    return out[:k]


def card(conn, topic: str = "", embedder=None, k_examples: int = 2) -> dict:
    mails = sent_emails(conn)
    edits = learned_edits(conn)
    if len(mails) < MIN_EMAILS:
        return {"enough_data": False, "emails_read": len(mails), "learned_from_your_edits": edits,
                "note": f"Fewer than {MIN_EMAILS} sent emails synced; write plainly and ask the user how they "
                        "like to sound. Sync more mail (SYNC_QUERY) to learn their style."}
    bodies = [m["body"] for m in mails]
    lens = [len(s.split()) for b in bodies for s in sentences(b) if len(s.split()) >= 3]
    words = sum(m["words"] for m in mails)
    spell = Counter()
    for b in bodies:
        spell.update(spelling_of(b))
    total = spell["british"] + spell["american"]
    spelling = ("british" if spell["british"] / total >= 0.7 else "american" if spell["american"] / total >= 0.7
                else "mixed") if total >= 3 else "unknown"
    contractions = sum(len(_CONTRACTION.findall(b)) for b in bodies) / max(words, 1) * 100
    formal = [m for m in mails if m["formal"]] or mails
    greetings = Counter(_shape(m["greeting"]) for m in formal if m["greeting"] and _FORMAL_GREETING.match(m["greeting"])) \
        or Counter(_shape(m["greeting"]) for m in formal if m["greeting"])
    signoffs = Counter(m["signoff"].rstrip(",.!").title() for m in formal if m["signoff"])
    q = statistics.quantiles(lens, n=4) if len(lens) >= 4 else [min(lens or [12]), statistics.median(lens or [15]),
                                                                    max(lens or [20])]
    return {
        "enough_data": True, "emails_read": len(mails), "formal_emails": len([m for m in mails if m["formal"]]),
        "sentence_words": {"median": round(statistics.median(lens), 1) if lens else None,
                           "typical_range": [round(q[0]), round(q[2])]},
        "contractions_per_100_words": round(contractions, 2),
        "uses_contractions": contractions >= 0.5,
        "spelling": spelling,
        "exclamations": sum(b.count("!") for b in bodies) > len(mails) * 0.3,
        "emoji": any(_EMOJI.search(b) for b in bodies),
        "greeting_formal": greetings.most_common(1)[0][0] if greetings else None,
        "signoff_formal": signoffs.most_common(1)[0][0] if signoffs else None,
        "phrases_you_use": _phrases(bodies),
        "learned_from_your_edits": edits,
        "examples": examples(formal, topic, embedder, k_examples),
        "note": "Match the tone, length and habits; take no facts from the examples.",
    }


def examples(mails: list[dict], topic: str, embedder=None, k: int = 2) -> list[dict]:
    cands = [m for m in mails if 20 <= m["words"] <= 300]
    if not cands:
        return []
    if embedder is not None and topic:
        try:
            v = embedder.embed([topic] + [m["subject"] + "\n" + m["body"][:600] for m in cands])
            sims = np.asarray(v[1:]) @ np.asarray(v[0])
            order = list(np.argsort(-sims))
        except Exception:  # noqa: BLE001 - embeddings down: longest formal first
            order = sorted(range(len(cands)), key=lambda i: -cands[i]["words"])
    else:
        order = sorted(range(len(cands)), key=lambda i: -cands[i]["words"])
    out = []
    for i in order[:k]:
        words = cands[i]["body"].split()
        out.append({"subject": cands[i]["subject"], "excerpt": " ".join(words[:90]) + (" ..." if len(words) > 90 else "")})
    return out