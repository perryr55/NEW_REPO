"""CV sections and entity regions.

A quote proves that text is in the CV, not that it belongs to the project the
model attached it to. ("Sharpe ratio of 1.6" may sit under project B while the
model put it under project A.) So the CV is cut into sections by its headings,
and each project / experience / achievement gets a region: from where its name
appears to where the next entity or section starts. A claim about an entity
must be quoted from inside that entity's region.
"""
import re
from dataclasses import dataclass

from app.profile.textmap import NormText

HEADINGS = [
    ("education", r"education|academic (?:details|qualifications?|background)|qualifications?"),
    ("skills", r"(?:technical |key |core )?skills(?: (?:and|&) (?:tools|interests|technologies))?|technologies|tools(?: and technologies)?|programming languages|tech stack"),
    ("projects", r"(?:academic |personal |key |technical |selected |major |research )?projects?"),
    ("experience", r"(?:work |professional |industry |research )?experiences?|internships?|employment(?: history)?"),
    ("achievements", r"(?:scholastic |academic )?achievements?|awards?(?: (?:and|&) (?:honou?rs|achievements))?|honou?rs|accomplishments|competitions"),
    ("coursework", r"(?:relevant |key )?(?:course ?work|courses)(?: (?:done|taken))?"),
    ("responsibilities", r"positions? of responsibility|leadership(?: experience)?|extra[- ]?curricular(?: activities)?|activities|volunteering"),
    ("publications", r"publications?|papers"),
    ("certifications", r"certifications?|licen[cs]es(?: (?:and|&) certifications)?"),
    ("summary", r"summary|profile|objective|about(?: me)?|career objective"),
    ("interests", r"interests|hobbies(?: (?:and|&) interests)?"),
]
_HEADING = [(kind, re.compile(rf"^\s*(?:{pat})\s*:?\s*$", re.I)) for kind, pat in HEADINGS]


@dataclass
class Section:
    kind: str
    heading: str
    start: int
    end: int


def sections(text: str) -> list[Section]:
    found, pos = [], 0
    for line in text.splitlines(keepends=True):
        stripped = re.sub(r"[_=\-•*#|]+", " ", line).strip()
        if 0 < len(stripped) <= 45:
            for kind, rx in _HEADING:
                if rx.match(stripped):
                    found.append((pos, kind, stripped))
                    break
        pos += len(line)
    out = [Section("header", "", 0, found[0][0] if found else len(text))]
    for i, (start, kind, heading) in enumerate(found):
        end = found[i + 1][0] if i + 1 < len(found) else len(text)
        out.append(Section(kind, heading, start, end))
    return out


def section_at(secs: list[Section], pos: int) -> Section:
    for s in secs:
        if s.start <= pos < s.end:
            return s
    return secs[-1]


def entity_regions(nt: NormText, secs: list[Section], kind: str | tuple, names: list[str],
                   leads: dict[str, str] | None = None) -> dict[str, tuple[int, int] | None]:
    """Region of each named entity inside sections of `kind` (or anywhere, if
    the CV has no such heading). `leads` (e.g. a role title) may start the
    region a little before the name when it precedes it on an earlier line."""
    leads = leads or {}
    kinds = (kind,) if isinstance(kind, str) else kind
    pool = [s for s in secs if s.kind in kinds] or [Section(kinds[0], "", 0, len(nt.original))]
    starts = {}
    for name in names:
        hits = [a for a, _ in nt.find_all(name) if any(s.start <= a < s.end for s in pool)] or \
               [a for a, _ in nt.find_all(name)]
        if not hits:
            starts[name] = None
            continue
        a = hits[0]
        lead = leads.get(name)
        if lead:
            before = [x for x, _ in nt.find_all(lead) if 0 <= a - x <= 200]
            if before:
                a = min(before)
        starts[name] = a
    ordered = sorted((a, n) for n, a in starts.items() if a is not None)
    regions = {n: None for n in names}
    for i, (a, n) in enumerate(ordered):
        sec_end = section_at(secs, a).end
        nxt = ordered[i + 1][0] if i + 1 < len(ordered) else len(nt.original)
        regions[n] = (a, min(sec_end, nxt) if nxt > a else sec_end)
    return regions