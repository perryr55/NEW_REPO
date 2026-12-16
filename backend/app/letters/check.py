"""Checks a tagged cover letter against its evidence pack. Deterministic, so the
same letter always gets the same verdict, and nothing here asks a model.

errors (must fix before saving)
  untagged_claim     a sentence states something about the user but cites nothing
  unknown_tag        a tag that is not in the pack (or a web source not passed)
  unsupported_number a number that is not in any cited item (units included)
  unclaimable_skill  the user claims a skill from do_not_claim, or one they have
                     no evidence for
  team_as_solo       cites team work but says "I built/led/created ..." alone
  unverified_fact    asserts an eligibility fact the profile has not confirmed
  placeholder        [Company], <name>, XYZ ...
  unknown_link       a URL that is not in the posting or a web source
warnings (worth fixing)
  wrong_entity       names one project but cites another's evidence
  weak_support       the sentence's meaning is far from what it cites (bge-m3)
  cliche, length, sentence_length, contractions, spelling, exclamation,
  repeated_edit      a phrase the user has replaced in an earlier letter
"""
import re

import numpy as np

from app.letters import pack as PK
from app.letters import style as ST
from app.skills.link import scan_all
from app.skills.taxonomy import label as tlabel

_TAG = re.compile(r"\s*\[((?:[EPW]\d+)(?:\s*,\s*[EPW]\d+)*)\]")
_BAD_TAG = re.compile(r"\[[^\]\n]{0,30}\]")
_FIRST = re.compile(r"\b(I|I'm|I've|I'd|my|me|we|our|us)\b")
_ACTION = re.compile(r"\b(built|developed|created|designed|implemented|led|wrote|trained|deployed|analy[sz]ed|modell?ed|"
                     r"managed|ran|achieved|won|reduced|improved|increased|delivered|completed|worked|assisted|"
                     r"organi[sz]ed|presented|researched|conducted|automated|published|cleared|passed|hold|am|have)\b",
                     re.I)
_SOLO = re.compile(r"\bI (?:single-handedly |independently |alone )?(built|developed|created|designed|implemented|led|"
                   r"wrote|trained|deployed|delivered|ran|made|engineered)\b", re.I)
_SHARED = re.compile(r"\b(we|our team|team of|as a team|with (?:a|my|two|three|four|five|\d+) \w+|together|jointly|"
                     r"co-\w+|co(?:authored|developed|wrote|founded|led)|my part|my role|I was responsible)\b", re.I)
_PLACEHOLDER = re.compile(r"\[(?:company|name|role|position|organi[sz]ation|hiring manager|date|your name)[^\]]*\]|"
                          r"<[^>]{1,30}>|\bXYZ\b|\bABC Corp\b|\{[^}]{1,30}\}", re.I)
_URL = re.compile(r"https?://\S+|\bwww\.\S+", re.I)
CLICHES = ["i am writing to express my interest", "passionate", "esteemed organi", "dynamic environment",
           "team player", "hard-working", "hardworking", "go-getter", "synergy", "leverage my", "delve",
           "i believe i would be a great fit", "perfect fit", "dream company", "highly motivated",
           "results-driven", "thinking outside the box", "to whom it may concern", "golden opportunity"]
_ELIG_WORDS = {"cgpa": re.compile(r"\b(cgpa|gpa)\b", re.I), "graduation": re.compile(r"\bgraduat\w+ in 20\d\d\b", re.I),
               "availability": re.compile(r"\bavailable\b", re.I), "percentage": re.compile(r"\d\s?%\s*(aggregate|in)", re.I)}


def parse(letter: str) -> list[dict]:
    """Sentences with their tags; tags are taken off the text."""
    out = []
    body = re.sub(r"\r", "", letter)
    for para_i, para in enumerate(re.split(r"\n\s*\n", body.strip())):
        for s in PK.sentences_of(para):
            tags = []
            for m in _TAG.finditer(s):
                tags += [t.strip() for t in m.group(1).split(",")]
            clean = _TAG.sub("", s).strip()
            if clean:
                out.append({"para": para_i, "text": clean, "tags": list(dict.fromkeys(tags))})
    return out


def clean(letter: str) -> str:
    paras = [re.sub(r"[ \t]+([.,;:!?])", r"\1", _TAG.sub("", p)).strip() for p in re.split(r"\n\s*\n", letter.strip())]
    return "\n\n".join(p for p in paras if p)


def _is_claim(s: str, conn, names) -> bool:
    low = s.lower()
    if any(n.lower() in low for n in names):
        return True
    if _FIRST.search(s) and (_ACTION.search(s) or PK.numbers(s) or scan_all(s, conn)):
        return True
    return False


def check(conn, pack: dict, letter: str, web_sources: list[dict] | None = None, embedder=None) -> dict:
    web = {w["id"]: w for w in (web_sources or []) if isinstance(w, dict) and re.fullmatch(r"W\d+", str(w.get("id", "")))}
    items = {e["id"]: e for e in pack["evidence"]}
    posting = {p["id"]: p for p in pack["posting"]}
    known = {**{k: f"{v['text']} {v.get('cv_words') or ''}" for k, v in items.items()},
             **{k: v["text"] for k, v in posting.items()},
             **{k: str(v.get("excerpt", "")) for k, v in web.items()}}
    names = sorted({e["about"].split("'")[1] for e in pack["evidence"] if "'" in e["about"]}, key=len, reverse=True)
    claimable = {c["skill"].lower() for c in pack["skills"]["claimable"]}
    related = {r["skill"].lower() for r in pack["skills"]["related_only"]}
    avoid = {d["skill"].lower() for d in pack["skills"]["do_not_claim"]}
    mine = set(pack.get("_claimable_ids") or [])
    posting_text = " ".join(p["text"] for p in pack["posting"])
    sents = parse(letter)
    errors, warnings = [], []

    def issue(lst, code, i, msg, fix=None):
        lst.append({"code": code, "sentence": i, "text": sents[i]["text"] if i is not None else None, "problem": msg,
                    **({"fix": fix} if fix else {})})

    stray = [t for t in _BAD_TAG.findall(letter) if not _TAG.fullmatch(" " + t) and not _PLACEHOLDER.fullmatch(t)]
    for t in stray:
        errors.append({"code": "unknown_tag", "sentence": None, "text": t,
                       "problem": f"'{t}' is not a tag in the form [E1] or [E1, P2]."})
    cited_skills = set()
    for i, s in enumerate(sents):
        text, tags = s["text"], s["tags"]
        bad = [t for t in tags if t not in known]
        if bad:
            issue(errors, "unknown_tag", i, f"Tags not in the pack: {bad}.",
                  "Use ids from the pack; for web facts pass web_sources with the same ids.")
        cited = " ".join(known[t] for t in tags if t in known)
        e_tags = [t for t in tags if t.startswith("E") and t in items]
        claim = _is_claim(text, conn, names)
        if claim and not tags:
            issue(errors, "untagged_claim", i, "States something about you but cites nothing.",
                  "Tag it with the evidence ids it relies on, or remove it.")
        have = PK.numbers(cited)
        for value, unit in PK.numbers(text):
            if re.fullmatch(r"20\d\d", value) and value in posting_text + cited:
                continue
            same = [u for v, u in have if v == value]
            if not same or (unit and all(u and u != unit for u in same)):
                shown = f"{value}{unit if unit in ('%', 'x', '×', 'k') else (' ' + unit if unit else '')}"
                issue(errors, "unsupported_number", i, f"'{shown}' is not in the cited items.",
                      "Use the number exactly as the evidence states it, with its unit, and cite that item.")
        first_person = bool(_FIRST.search(text))
        for m in scan_all(text, conn):
            label = m["raw"].lower()
            names_ = {label, tlabel(conn, m["skill_id"]).lower()}
            if not first_person or not e_tags:
                continue
            in_cited = m["raw"].lower() in cited.lower()
            if names_ & avoid and not names_ & claimable:
                issue(errors, "unclaimable_skill", i, f"Claims {m['raw']}, which the pack says not to claim.",
                      "Remove it, or say plainly that you are learning it.")
            elif names_ & related and not names_ & claimable:
                if not re.search(r"\b(related|similar|transfer\w*|learning|pick up|new to)\b", text, re.I):
                    issue(errors, "unclaimable_skill", i, f"{m['raw']} is only related to what you have used.",
                          "Say which tool you used and that it is related, not the same.")
            elif mine and m["skill_id"] not in mine and not in_cited and not names_ & claimable:
                issue(errors, "unclaimable_skill", i, f"{m['raw']} is not in your profile's evidence.",
                      "Remove it, or add the evidence to your profile first.")
            cited_skills |= names_
        if e_tags and any(items[t]["team"] for t in e_tags) and _SOLO.search(text) and not _SHARED.search(text):
            issue(errors, "team_as_solo", i, "Cites team work but reads as if you did it alone.",
                  "Say 'we' or 'in a team of N', and what your part was.")
        mentioned = [n for n in names if n.lower() in text.lower()]
        if mentioned and e_tags:
            abouts = {items[t]["about"] for t in e_tags}
            if not any(n in a for n in mentioned for a in abouts) and not any(items[t]["about"] == "you" for t in e_tags):
                issue(warnings, "wrong_entity", i, f"Names {mentioned[0]} but cites evidence about {sorted(abouts)[0]}.")
        for key in pack["eligibility"].get("unverified") or []:
            for word, rx in _ELIG_WORDS.items():
                if word in key.lower() and rx.search(text):
                    issue(errors, "unverified_fact", i, f"Asserts your {word}, which is not confirmed in your profile.",
                          "Leave it out, or add it to your profile first.")
        if _PLACEHOLDER.search(text):
            issue(errors, "placeholder", i, "Contains a placeholder.", "Write the actual name or leave it out.")
        for url in _URL.findall(text):
            if url.rstrip(".,)") not in posting_text and not any(url.rstrip(".,)") in str(w.get("url", "")) for w in web.values()):
                issue(errors, "unknown_link", i, f"Link {url} is not from the posting or a web source.")
        if embedder is not None and claim and cited:
            try:
                a, b = embedder.embed([text, cited[:1500]])
                cos = float(np.dot(a, b))
                if cos < 0.45:
                    issue(warnings, "weak_support", i, f"Meaning is far from what it cites (cosine {cos:.2f}).")
            except Exception:  # noqa: BLE001 - embeddings down: skip this warning
                pass

    plain = clean(letter)
    low = plain.lower()
    for c in CLICHES:
        if c in low:
            warnings.append({"code": "cliche", "sentence": None, "text": c, "problem": f"'{c}' is a stock phrase.",
                             "fix": "Say the specific thing instead."})
    words = len(plain.split())
    lo, hi = pack["words"]["min"], pack["words"]["max"]
    if not lo * 0.85 <= words <= hi * 1.1:
        warnings.append({"code": "length", "sentence": None, "text": None,
                         "problem": f"{words} words; aim for {lo}-{hi} for a {pack['format']}."})
    st = pack.get("style") or {}
    if st.get("enough_data"):
        rng = st["sentence_words"]["typical_range"]
        long_ = [i for i, s in enumerate(sents) if len(s["text"].split()) > max(rng[1] * 1.8, 32)]
        for i in long_[:3]:
            issue(warnings, "sentence_length", i, f"{len(sents[i]['text'].split())} words; you usually write "
                  f"{rng[0]}-{rng[1]}.")
        if not st["uses_contractions"] and ST._CONTRACTION.search(plain):
            warnings.append({"code": "contractions", "sentence": None, "text": ST._CONTRACTION.search(plain).group(0),
                             "problem": "You rarely use contractions in your emails."})
        if st["spelling"] in ("british", "american"):
            conv = ST.british_form if st["spelling"] == "british" else ST.american_form
            wrong = sorted({w for w in re.findall(r"[A-Za-z]+", plain) if conv(w)})
            if wrong:
                warnings.append({"code": "spelling", "sentence": None, "text": ", ".join(wrong),
                                 "problem": f"You write {st['spelling'].title()} English.",
                                 "fix": ", ".join(f"{w} -> {conv(w)}" for w in wrong)})
        if not st["exclamations"] and "!" in plain:
            warnings.append({"code": "exclamation", "sentence": None, "text": "!",
                             "problem": "You rarely use exclamation marks."})
    for ed in st.get("learned_from_your_edits") or []:
        if ed["you_replaced"] and re.search(rf"\b{re.escape(ed['you_replaced'])}\b", low):
            warnings.append({"code": "repeated_edit", "sentence": None, "text": ed["you_replaced"],
                             "problem": f"You replaced '{ed['you_replaced']}' with '{ed['with'] or '(nothing)'}' before."})

    req = [c for c in pack["skills"]["claimable"] if c["strength"] == "required"]
    covered = [c["skill"] for c in req if c["skill"].lower() in cited_skills or c["skill"].lower() in low]
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "coverage": {"required_you_can_claim": [c["skill"] for c in req], "addressed": covered,
                         "not_addressed": [c["skill"] for c in req if c["skill"] not in covered]},
            "stats": {"words": words, "sentences": len(sents), "tagged": sum(1 for s in sents if s["tags"])},
            "pack_hash": pack["pack_hash"], "clean_letter": plain}