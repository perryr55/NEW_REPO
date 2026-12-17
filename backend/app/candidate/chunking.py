"""Contextual, hierarchical chunking of one CV version.

A CV is not cut every N tokens. It is cut along its own structure:

    document  the version itself
      section     Education, Projects, Experience, Publications, Skills, ...
        entity      one project, one role, one degree (named in the verified facts)
          claim       one bullet or sentence: the unit that is searched and cited

Every claim keeps two texts:
  original_text  the CV's exact words with their character span, the only thing
                 ever quoted;
  context_text   a header built by code from the structure ("CV: Finance CV v2
                 (Finance and accounting) | Section: Projects | Project: Mortgage
                 default model | Kind: outcome"). It is embedded and indexed with the
                 claim, so "achieved 0.82 ROC-AUC" still knows which project and
                 which CV it belongs to (contextual retrieval), but it is never cited.

Hard-wrapped lines are rejoined into sentences before splitting, and claim kinds
use verbs from any field (taught, drafted, negotiated, treated, designed), not
only engineering words.
"""
import hashlib
import json
import re

from app.letters.pack import numbers
from app.profile.sections import entity_regions, sections
from app.profile.textmap import NormText

ENTITY_KINDS = {"project": ("projects",), "experience": ("experience", "responsibilities")}
_BULLET = re.compile(r"^\s*(?:[-*\u2022\u25aa\u25cf\u25e6\u2023\u2043\u27a2>]|\d+[.)])\s+")
_SENT = re.compile(r"(?<=[.;!?])\s+(?=[A-Z(\"'\u201c])")
_LIST_PREFIX = re.compile(r"^\s*(?:languages?|tools?|software|frameworks?|skills?|technologies|platforms|"
                          r"certifications?|interests?|coursework|courses)\s*:", re.I)
_OUTCOME = re.compile(r"\b(?:increas|reduc|improv|achiev|won|grew|grow|saved|rais|cut|boost|rank|secur|award|"
                      r"deliver|exceed|doubl|tripl|converted|closed|published|selected|placed|finalist|winner|reach|top\s?\d)", re.I)
_RESP = re.compile(r"\b(?:led|lead|manag|coordinat|organi[sz]|supervis|mentor|head|oversaw|oversee|handl|conduct|"
                   r"represent|taught|teach|chair|captain|convened|volunteer)", re.I)
_METHOD = re.compile(r"\b(?:using|applied|appl(?:y|ied)|implement|develop|design|built|build|model|analy[sz]|research|"
                     r"draft|wrote|writ|creat|survey|interview|test|evaluat|train|negotiat|treat|diagnos|audit|"
                     r"prepar|plann|program|simulat|fabricat|prototyp|curat|edit|produc|campaign|pitch)", re.I)
_UNIT_NUM = re.compile(r"\d[\d,.]*\s*(?:%|x\b|\u00d7|k\b|lakh|crore|cr\b|million|bn|billion|bps|"
                       r"users|clients|students|patients|participants)|[$\u20b9\u00a3\u20ac]\s?\d|\brs\.?\s?\d|\binr\s?\d", re.I)
_CRED = re.compile(r"\b(?:b\.?\s?tech|m\.?\s?tech|b\.?\s?sc|m\.?\s?sc|b\.?\s?a\b|m\.?\s?a\b|b\.?\s?com|m\.?\s?com|bba|mba|"
                   r"llb|llm|mbbs|phd|ph\.d|bachelor|master|diploma|degree|cgpa|gpa|class (?:x|xii|10|12)|"
                   r"certified|certificate|cfa|frm|acca|level [i1-3])", re.I)


def norm(text: str) -> str:
    t = _BULLET.sub("", text or "").lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w%.\u20b9$]+", " ", t)).strip()


def norm_hash(text: str) -> str:
    return hashlib.sha1(norm(text).encode()).hexdigest()[:20]


SECTION_DEFAULT = {"achievements": "outcome", "responsibilities": "responsibility", "publications": "publication",
                   "interests": "interest", "summary": "description", "coursework": "credential"}
_CONTINUES = re.compile(r"(?:[,\-\u2013&/(]|\b(?:and|or|of|with|for|to|in|on|the|a|an|by|using|across|from|at|via))\s*$", re.I)


def claim_kind(text: str, section_kind: str, in_entity: bool) -> str:
    if section_kind in ("skills",) or _LIST_PREFIX.match(text):
        return "tool"
    if section_kind in ("education", "certifications") or (not in_entity and _CRED.search(text)):
        return "credential"
    if section_kind in ("publications", "interests"):
        return SECTION_DEFAULT[section_kind]
    if _UNIT_NUM.search(text) or _OUTCOME.search(text):
        return "outcome"
    if _RESP.search(text):
        return "responsibility"
    if _METHOD.search(text):
        return "method"
    return SECTION_DEFAULT.get(section_kind, "description" if in_entity else "other")


def _units(text: str, base: int) -> list[tuple[int, int]]:
    """Spans of logical lines: a bullet starts a unit; a wrapped line continues
    the one above unless that one ended a sentence or a blank line came between."""
    units, cur, pos, prev_blank = [], None, 0, True
    for line in text.splitlines(keepends=True):
        body = line.strip()
        a = pos + (len(line) - len(line.lstrip()))
        b = pos + len(line.rstrip())
        if not body:
            prev_blank = True
        else:
            prev = text[cur[0]:cur[1]] if cur else ""
            continues = bool(cur) and not prev_blank and not _BULLET.match(line) and not _LIST_PREFIX.match(line) and (
                body[:1].islower() or body[:1] in "(&" or bool(_CONTINUES.search(prev)))
            starts = not continues
            if starts:
                if cur:
                    units.append(cur)
                cur = [a, b]
            else:
                cur[1] = b
            prev_blank = False
        pos += len(line)
    if cur:
        units.append(cur)
    return [(base + a, base + b) for a, b in units]


def _sentences(text: str, a: int, b: int) -> list[tuple[int, int]]:
    piece = text[a:b]
    out, start = [], 0
    for m in _SENT.finditer(piece):
        out.append((a + start, a + m.start()))
        start = m.end()
    out.append((a + start, b))
    return [(x, y) for x, y in out if y - x > 0]


def _claims(text: str, a: int, b: int, header: list[str] = ()) -> list[tuple[int, int]]:
    """Claim spans in [a, b). Header lines of an entity (its name, role, period,
    short and with no full stop) describe the entity and are not claims."""
    spans, low_head = [], [h.lower() for h in header if h]
    for ua, ub in _units(text[a:b], a):
        unit = text[ua:ub]
        if low_head and len(unit) < 120 and not unit.rstrip().endswith(".") and \
                any(h in unit.lower() for h in low_head):
            continue
        for sa, sb in _sentences(text, ua, ub):
            seg = text[sa:sb]
            sa += len(seg) - len(_BULLET.sub("", seg, count=1)) if _BULLET.match(seg) else 0
            if len(text[sa:sb].strip()) >= 12:
                spans.append((sa, sb))
    return spans


def _entity_meta(facts: list[dict]) -> dict:
    """Name, role, org and period of each project / role from the verified facts."""
    meta = {}
    for f in facts:
        if f["entity_type"] not in ENTITY_KINDS or f["field"] not in ("name", "role", "period", "org", "kind"):
            continue
        meta.setdefault((f["entity_type"], f["entity_key"]), {})[f["field"]] = f["value"]
    return meta


def context_header(cv_label: str, section: str, etype: str | None, ename: str | None, meta: dict, kind: str) -> str:
    parts = [f"CV: {cv_label}", f"Section: {section}"]
    if etype and ename:
        who = {"project": "Project", "experience": "Role"}.get(etype, etype.title())
        extra = " \u00b7 ".join(str(meta[k]) for k in ("role", "kind", "period") if meta.get(k) and str(meta[k]) not in ename)
        parts.append(f"{who}: {ename}" + (f" ({extra})" if extra else ""))
    parts.append(f"Kind: {kind}")
    return " | ".join(parts)


def build(doc: dict, facts: list[dict], cv_label: str) -> list[dict]:
    """All chunks of one CV version. `doc` has id and text; `facts` are its facts
    (any status: names of projects and roles are needed even before review)."""
    text = doc["text"]
    secs = sections(text)
    nt = NormText(text)
    meta = _entity_meta(facts)
    did = doc["id"]
    rows = [{"id": f"{did}:d", "level": "document", "parent_id": None, "section_kind": None, "section_heading": None,
             "entity_type": None, "entity_key": None, "claim_kind": None, "original_text": text[:300],
             "span_start": 0, "span_end": len(text), "context_text": f"CV: {cv_label}", "numbers": []}]
    regions = []
    for etype, kinds in ENTITY_KINDS.items():
        names = sorted({k for (t, k) in meta if t == etype})
        leads = {k: meta[(etype, k)].get("role") for k in names if meta[(etype, k)].get("role")} if etype == "experience" else {}
        for name, reg in entity_regions(nt, secs, kinds, names, leads).items():
            if reg:
                regions.append((reg[0], reg[1], etype, name))
    regions.sort()
    for si, s in enumerate(secs):
        heading = s.heading or ("Header" if s.kind == "header" else s.kind.title())
        sid = f"{did}:s{si}"
        rows.append({"id": sid, "level": "section", "parent_id": f"{did}:d", "section_kind": s.kind,
                     "section_heading": heading, "entity_type": None, "entity_key": None, "claim_kind": None,
                     "original_text": text[s.start:s.end].strip()[:300], "span_start": s.start, "span_end": s.end,
                     "context_text": f"CV: {cv_label} | Section: {heading}", "numbers": []})
        inside = [r for r in regions if s.start <= r[0] < s.end]
        cursor = s.start + len(s.heading) if s.heading else s.start
        blocks = []
        for a, b, etype, name in inside:
            if a > cursor:
                blocks.append((cursor, a, None, None))
            blocks.append((a, min(b, s.end), etype, name))
            cursor = max(cursor, min(b, s.end))
        if cursor < s.end:
            blocks.append((cursor, s.end, None, None))
        for a, b, etype, name in blocks:
            parent = sid
            if etype:
                eid = f"{did}:e{len(rows)}"
                m = meta.get((etype, name), {})
                header = [name, *(str(m[k]) for k in ("role", "period", "org") if m.get(k))]
                rows.append({"id": eid, "level": "entity", "parent_id": sid, "section_kind": s.kind,
                             "section_heading": heading, "entity_type": etype, "entity_key": name, "claim_kind": None,
                             "original_text": text[a:b].strip()[:1500], "span_start": a, "span_end": b,
                             "context_text": context_header(cv_label, heading, etype, name, m, "entity"), "numbers": []})
                parent = eid
            else:
                header, m = [], {}
            for ca, cb in _claims(text, a, b, header):
                original = text[ca:cb].strip()
                if s.kind == "header" and (len(original) < 60 or re.search(r"@|\[phone\]|linkedin|github\.com|https?://", original, re.I)):
                    continue                   # contact lines are not claims
                kind = claim_kind(original, s.kind, bool(etype))
                rows.append({"id": f"{did}:c{len(rows)}", "level": "claim", "parent_id": parent, "section_kind": s.kind,
                             "section_heading": heading, "entity_type": etype, "entity_key": name, "claim_kind": kind,
                             "original_text": original, "span_start": ca, "span_end": cb,
                             "context_text": context_header(cv_label, heading, etype, name, m, kind),
                             "numbers": [f"{v}{u}" for v, u in numbers(original)]})
    for i, r in enumerate(rows):
        r["position"] = i
        r["document_id"] = did
        r["norm_hash"] = norm_hash(r["original_text"])
    return rows


def save(conn, doc_id: int, rows: list[dict]) -> None:
    ids = [r["id"] for r in conn.execute("SELECT id FROM cv_chunks WHERE document_id=?", (doc_id,))]
    if ids:
        conn.execute(f"DELETE FROM cv_chunks_fts WHERE chunk_id IN ({','.join('?' * len(ids))})", ids)
    conn.execute("DELETE FROM cv_chunks WHERE document_id=?", (doc_id,))
    for r in rows:
        conn.execute("INSERT INTO cv_chunks (id, document_id, level, parent_id, position, section_kind, section_heading, "
                     "entity_type, entity_key, claim_kind, original_text, span_start, span_end, context_text, numbers, "
                     "norm_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (r["id"], doc_id, r["level"], r["parent_id"], r["position"], r["section_kind"], r["section_heading"],
                      r["entity_type"], r["entity_key"], r["claim_kind"], r["original_text"], r["span_start"],
                      r["span_end"], r["context_text"], json.dumps(r["numbers"]), r["norm_hash"]))
        if r["level"] == "claim":
            conn.execute("INSERT INTO cv_chunks_fts (chunk_id, context_text, original_text) VALUES (?,?,?)",
                         (r["id"], r["context_text"], r["original_text"]))


def embed_text(row) -> str:
    return f"{row['context_text']}\n{row['original_text']}"
