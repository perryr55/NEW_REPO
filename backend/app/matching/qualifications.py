"""Professional qualifications with ordered stages (CA Inter before CA Final,
CFA Level I before II). A small, closed list written by hand: unlike skills or
fields, these are a few dozen well-known exams, and the order of stages is what
matters ("CFA Level II candidate" meets "CFA Level I cleared").

Status: cleared (passed, qualified, completed) or pursuing (candidate,
registered, appearing, enrolled). Being at a later stage implies the earlier
stages were cleared.
"""
import re

QUALS = {  # id: (label, aliases, stages as (name, aliases))
    "ca": ("Chartered Accountancy (ICAI)", ["chartered accountancy", "chartered accountant", "ca", "icai"],
           [("foundation", ["foundation", "cpt"]), ("intermediate", ["intermediate", "inter", "ipcc"]),
            ("final", ["final"])]),
    "cs": ("Company Secretary (ICSI)", ["company secretary", "cs", "icsi"],
           [("executive", ["executive", "cseet"]), ("professional", ["professional"])]),
    "cma": ("Cost and Management Accountancy (ICMAI)", ["cost and management accountant", "cma", "icwa", "icmai"],
            [("foundation", ["foundation"]), ("intermediate", ["intermediate", "inter"]), ("final", ["final"])]),
    "cfa": ("CFA (CFA Institute)", ["chartered financial analyst", "cfa"],
            [("level 1", ["level 1", "level i", "l1", "level-1"]), ("level 2", ["level 2", "level ii", "l2", "level-2"]),
             ("level 3", ["level 3", "level iii", "l3", "level-3"])]),
    "frm": ("FRM (GARP)", ["financial risk manager", "frm"], [("part 1", ["part 1", "part i"]), ("part 2", ["part 2", "part ii"])]),
    "acca": ("ACCA", ["acca"], [("applied knowledge", ["applied knowledge"]), ("applied skills", ["applied skills"]),
                               ("strategic professional", ["strategic professional"])]),
    "cpa": ("CPA (US)", ["certified public accountant", "cpa"], []),
    "nism": ("NISM certification", ["nism"], []),
    "actuarial": ("Actuarial exams (IAI/IFoA)", ["actuarial science", "actuarial", "iai", "ifoa"], []),
    "pmp": ("PMP", ["pmp", "project management professional"], []),
    "bar": ("Enrolled advocate (Bar Council)", ["bar council", "enrolled advocate"], []),
}
CASE_SENSITIVE = {"ca", "cs", "cma", "cfa", "frm", "acca", "cpa", "nism", "iai", "pmp", "icai", "icsi", "icwa", "icmai", "ifoa"}
_CLEARED = re.compile(r"\b(cleared|passed|qualified|completed|certified|holder|charterholder)\b", re.I)
_PURSUING = re.compile(r"\b(candidate|pursuing|registered|appearing|enrolled|aspirant|awaiting|preparing|student)\b", re.I)


def _alias_rx(alias: str, loose: bool = False):
    upper = alias in CASE_SENSITIVE and not loose
    a = re.escape(alias.upper() if upper else alias)
    return re.compile(rf"(?<![\w.]){a}(?![\w])", 0 if upper else re.I)


def stage_index(qid: str, stage: str | None) -> int | None:
    if stage is None:
        return None
    names = [s[0] for s in QUALS[qid][2]]
    return names.index(stage) if stage in names else None


def label(qid: str, stage: str | None = None) -> str:
    return QUALS[qid][0] + (f" {stage.title()}" if stage else "")


def mentions(text: str, loose: bool = False) -> list[dict]:
    """Each qualification named, with the stage and status written next to it.
    Short names (CA, CS, CFA) count only in capitals, unless `loose` (a CV's
    qualifications line or the user's own words, where "ca inter" is meant)."""
    out, taken = [], []
    for qid, (_, aliases, stages) in QUALS.items():
        for alias in sorted(aliases, key=len, reverse=True):
            for m in _alias_rx(alias, loose).finditer(text):
                if any(m.start() < b and a < m.end() for a, b in taken):
                    continue
                taken.append(m.span())
                after = text[m.end(): m.end() + 40]
                stop = re.search(r"[/,;]|\bor\b|\band\b", after)
                near = after[:stop.start()] if stop else after
                stage = None
                for name, st_aliases in stages:
                    if any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", near, re.I) for a in st_aliases):
                        stage = name
                window = text[max(0, m.start() - 30): m.end() + 40]
                status = "cleared" if _CLEARED.search(window) else "pursuing" if _PURSUING.search(window) else None
                out.append({"qid": qid, "stage": stage, "status": status, "raw": text[m.start(): m.end() + len(near)].strip(),
                            "start": m.start()})
    return sorted(out, key=lambda x: x["start"])


def parse(text: str) -> dict | None:
    """One qualification from a CV line or the user's words."""
    found = mentions(text, loose=True)
    return {k: found[0][k] for k in ("qid", "stage", "status", "raw")} if found else None


def meets(have: list[dict], need: dict) -> str:
    """need: {"qid", "stage" or None, "need": "cleared" | "pursuing"}.
    pass / fail / unknown (status not stated, or no qualifications on record)."""
    same = [h for h in have if h["qid"] == need["qid"]]
    if not same:
        return "fail"
    want = stage_index(need["qid"], need.get("stage"))
    states = []
    for h in same:
        mine = stage_index(h["qid"], h.get("stage"))
        if want is None or (mine is not None and mine > want):
            ok_stage, at_stage = True, mine is not None and want is not None and mine > want
        elif mine is None:
            states.append("unknown")
            continue
        else:
            ok_stage, at_stage = mine == want, False
        if not ok_stage:
            states.append("fail")
        elif need["need"] == "pursuing" or at_stage or h.get("status") == "cleared":
            states.append("pass")
        elif h.get("status") is None:
            states.append("unknown")
        else:
            states.append("fail")
    return "pass" if "pass" in states else "unknown" if "unknown" in states else "fail"