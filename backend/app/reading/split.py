"""Split one newsletter email into separate articles.

Two shapes, decided per email from its layout:
  digest     a list of article cards: a title that is a link, a teaser line,
             often an author and a reading time (Medium's daily digest). Each
             card is one item, marked "teaser": the article itself is elsewhere.
  full text  the writing is in the email (Finshots, most Substacks). One story
             with sub-headings ("The Story", "Why it matters") stays one item;
             an email of several stories, each with its own link (or several
             same-level stories under no single headline), is split per story.
Footers, "view in browser", unsubscribe and social links, and sponsor sections
are dropped. The layout comes from the HTML (headings, paragraphs, list items);
for plain-text mail, short lines without a full stop are taken as headings.
"""
import re

_BOILER = re.compile(
    r"unsubscribe|view (?:this )?(?:email )?(?:in|on) (?:your |a )?(?:browser|web)|manage (?:your )?(?:preferences|"
    r"subscriptions?|settings)|update your preferences|privacy policy|terms of (?:service|use)|all rights reserved|"
    r"©|copyright \d|you(?:'re| are) receiving|why did i get this|sent to \S+@|forward(?:ed)? (?:this|to a friend)|"
    r"follow us|open in (?:the )?app|get the app|download the app|help cent(?:er|re)|sign in|log in|"
    r"share this (?:email|post)|refer a friend|^read online$|^see more$|^see all$|^view all$", re.I)
_SPONSOR = re.compile(r"\b(sponsored|sponsor|in partnership with|presented by|advertisement|partner content|"
                      r"brought to you by|promoted)\b", re.I)
_NOT_ARTICLE_URL = re.compile(r"unsubscribe|/settings|/preferences|/me/|/m/signin|/login|mailto:|"
                              r"(?:twitter|x|facebook|instagram|linkedin|youtube|t)\.(?:com|me)/(?!.*/(?:p|post|pulse)/)",
                              re.I)
_READ_MORE = re.compile(r"^(read (?:more|the (?:full )?(?:story|article|post))|continue reading|full story|"
                        r"read on (?:\w+\s?){0,3})\W*$", re.I)
_MINUTES = re.compile(r"(\d{1,3})\s*min(?:ute)?s?\s*read", re.I)
_BY = re.compile(r"^(?:by\s+)?([A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+){0,3})(?:\s+in\s+[^·|]+)?\s*(?:·|\||$)")
_SUBJECT_PREFIX = re.compile(r"^\s*(?:\[[^\]]+\]\s*|(?:newsletter|digest|daily|weekly)\s*[:|-]\s*)", re.I)
MAX_TEXT = 20000


def _is_head(b: dict) -> bool:
    return b["k"].startswith("h")


def _norm(t: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (t or "").lower()).split())


def _words(t: str) -> int:
    return len(t.split())


def blocks_from_plain(text: str) -> list[dict]:
    out = []
    for para in re.split(r"\n\s*\n", text or ""):
        para = " ".join(para.split())
        if not para:
            continue
        is_head = _words(para) <= 12 and not re.search(r"[.!?:;,]$", para) and "\n" not in para
        out.append({"k": "h2" if is_head else "p", "text": para})
    return out


def _link_map(links: list[dict]) -> dict:
    out = {}
    for ln in links:
        key = _norm(ln.get("anchor") or "")
        url = ln.get("url") or ""
        if key and url.startswith("http") and not _NOT_ARTICLE_URL.search(url) and key not in out:
            out[key] = url
    return out


def _title_link(block: dict, lmap: dict) -> str | None:
    if not (_is_head(block) or block["k"] in ("p", "li")) or not 3 <= _words(block["text"]) <= 22:
        return None
    if _BOILER.search(block["text"]) or _READ_MORE.match(block["text"]):
        return None
    return lmap.get(_norm(block["text"]))


def _meta(text: str) -> tuple[str | None, int | None, bool]:
    """(author, minutes, is_meta_line) from a line like 'Jane Doe in TDS · 5 min read'."""
    m = _MINUTES.search(text)
    minutes = int(m.group(1)) if m else None
    short = _words(text) <= 14
    a = _BY.match(text) if short and (minutes or "·" in text or text.lower().startswith("by ")) else None
    return (a.group(1) if a else None), minutes, bool(short and (minutes or a))


def _clean_subject(subject: str) -> str:
    return _SUBJECT_PREFIX.sub("", subject or "").strip() or "Newsletter"


def split(subject: str, blocks: list[dict] | None, links: list[dict], body: str = "") -> tuple[str, list[dict]]:
    """Returns (shape, items); each item: title, url, author, read_minutes, text, text_kind."""
    blocks = [b for b in (blocks or blocks_from_plain(body)) if b["text"].strip()]
    lmap = _link_map(links)
    keep = [b for b in blocks if not (_words(b["text"]) <= 30 and _BOILER.search(b["text"]))]
    cards = [i for i, b in enumerate(keep) if _title_link(b, lmap)]
    body_words = sum(_words(b["text"]) for b in keep)
    if len(cards) >= 3 and body_words / len(cards) <= 90:
        return "digest", _digest(keep, cards, lmap)
    return "full", _full(subject, keep, lmap)


def _digest(keep, cards, lmap) -> list[dict]:
    items = []
    for n, i in enumerate(cards):
        end = cards[n + 1] if n + 1 < len(cards) else min(len(keep), i + 6)
        title = keep[i]["text"]
        author, minutes, teaser = None, None, []
        for b in keep[i + 1:end][:5]:
            if _SPONSOR.search(b["text"]) and _words(b["text"]) <= 8:
                break
            a, mins, is_meta = _meta(b["text"])
            author, minutes = author or a, minutes or mins
            if not is_meta and not _READ_MORE.match(b["text"]):
                teaser.append(b["text"])
        if _SPONSOR.search(title):
            continue
        items.append({"title": title, "url": _title_link(keep[i], lmap), "author": author, "read_minutes": minutes,
                      "text": " ".join(teaser)[:2000], "text_kind": "teaser"})
    return items


def _full(subject, keep, lmap) -> list[dict]:
    keep = _drop_sponsors(keep)
    heads = [i for i, b in enumerate(keep) if _is_head(b) and 2 <= _words(b["text"]) <= 20]
    sections = []
    if heads:
        for n, h in enumerate(heads):
            end = heads[n + 1] if n + 1 < len(heads) else len(keep)
            sections.append((keep[h], keep[h + 1:end]))
    all_levels = [keep[h]["k"] for h in heads]
    top = min(all_levels) if all_levels else None
    single_headline = all_levels.count(top) == 1 if top else True
    sections = [(hb, body) for hb, body in sections if sum(_words(b["text"]) for b in body) >= 40]
    linked = sum(1 for hb, body in sections if _title_link(hb, lmap) or any(
        _READ_MORE.match(b["text"]) and lmap.get(_norm(b["text"])) for b in body))
    multi = len(sections) >= 2 and (linked >= 2 or (not single_headline and len(sections) >= 3))
    if not multi:
        headline = next((b for b in keep if b["k"] == top), None) if top and single_headline else None
        title = headline["text"] if headline else _clean_subject(subject)
        return _item(title, headline, [b for b in keep if b is not headline], lmap, keep_heads=True)
    items = []
    for hb, body in sections:
        items += _item(hb["text"], hb, body, lmap)
    return items


def _drop_sponsors(keep: list[dict]) -> list[dict]:
    """Remove a sponsor heading and everything under it, up to the next heading."""
    out, skipping = [], False
    for b in keep:
        if _is_head(b):
            skipping = bool(_SPONSOR.search(b["text"]))
        elif _SPONSOR.search(b["text"]) and _words(b["text"]) <= 8:
            continue
        if not skipping:
            out.append(b)
    return out


def _item(title, head, body, lmap, keep_heads=False) -> list[dict]:
    url = _title_link(head, lmap) if head else None
    paras, minutes, author = [], None, None
    for b in body:
        if _READ_MORE.match(b["text"]):
            url = url or lmap.get(_norm(b["text"]))
            continue
        a, mins, is_meta = _meta(b["text"])
        if is_meta:
            author, minutes = author or a, minutes or mins
            continue
        if _is_head(b) and not keep_heads:
            continue
        paras.append(b["text"])
    text = "\n\n".join(paras)[:MAX_TEXT]
    if not text.strip():
        return []
    kind = "teaser" if _words(text) < 80 and url else "full"
    return [{"title": title, "url": url, "author": author, "read_minutes": minutes, "text": text, "text_kind": kind}]