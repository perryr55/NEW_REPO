"""Fields of study, on UNESCO's ISCED-F 2013 (11 broad, 29 narrow, ~80 detailed
fields). A code's prefix is its parent: 0411 Accounting and taxation sits under
041 Business and administration, under 04 Business, administration and law.

Postings and profiles are both mapped to codes, so "Commerce graduates" (041)
accepts a B.Com in Accounting (0411), and "Engineering branches" (07 + 061, since
ISCED files computer science under ICT) accepts CSE. Indian names (branches,
streams, degree specialisations) are aliases onto these codes; a name that is
not recognised is never guessed: it is "unknown", with a suggestion of the
closest field (by meaning) for the user to confirm.
"""
import re

import numpy as np

ISCED_F = {
    "00": "Generic programmes and qualifications", "001": "Basic programmes and qualifications",
    "0011": "Basic programmes and qualifications", "002": "Literacy and numeracy", "0021": "Literacy and numeracy",
    "003": "Personal skills and development", "0031": "Personal skills and development",
    "01": "Education", "011": "Education", "0111": "Education science", "0112": "Training for pre-school teachers",
    "0113": "Teacher training without subject specialisation", "0114": "Teacher training with subject specialisation",
    "02": "Arts and humanities", "021": "Arts", "0211": "Audio-visual techniques and media production",
    "0212": "Fashion, interior and industrial design", "0213": "Fine arts", "0214": "Handicrafts",
    "0215": "Music and performing arts", "022": "Humanities (except languages)", "0221": "Religion and theology",
    "0222": "History and archaeology", "0223": "Philosophy and ethics", "023": "Languages",
    "0231": "Language acquisition", "0232": "Literature and linguistics",
    "03": "Social sciences, journalism and information", "031": "Social and behavioural sciences",
    "0311": "Economics", "0312": "Political sciences and civics", "0313": "Psychology",
    "0314": "Sociology and cultural studies", "032": "Journalism and information", "0321": "Journalism and reporting",
    "0322": "Library, information and archival studies",
    "04": "Business, administration and law", "041": "Business and administration", "0411": "Accounting and taxation",
    "0412": "Finance, banking and insurance", "0413": "Management and administration",
    "0414": "Marketing and advertising", "0415": "Secretarial and office work", "0416": "Wholesale and retail sales",
    "0417": "Work skills", "042": "Law", "0421": "Law",
    "05": "Natural sciences, mathematics and statistics", "051": "Biological and related sciences", "0511": "Biology",
    "0512": "Biochemistry", "052": "Environment", "0521": "Environmental sciences",
    "0522": "Natural environments and wildlife", "053": "Physical sciences", "0531": "Chemistry",
    "0532": "Earth sciences", "0533": "Physics", "054": "Mathematics and statistics", "0541": "Mathematics",
    "0542": "Statistics",
    "06": "Information and Communication Technologies", "061": "Information and Communication Technologies",
    "0611": "Computer use", "0612": "Database and network design and administration",
    "0613": "Software and applications development and analysis",
    "07": "Engineering, manufacturing and construction", "071": "Engineering and engineering trades",
    "0711": "Chemical engineering and processes", "0712": "Environmental protection technology",
    "0713": "Electricity and energy", "0714": "Electronics and automation", "0715": "Mechanics and metal trades",
    "0716": "Motor vehicles, ships and aircraft", "0719": "Engineering and engineering trades not elsewhere classified",
    "072": "Manufacturing and processing", "0721": "Food processing", "0722": "Materials (glass, paper, plastic and wood)",
    "0723": "Textiles (clothes, footwear and leather)", "0724": "Mining and extraction",
    "073": "Architecture and construction", "0731": "Architecture and town planning", "0732": "Building and civil engineering",
    "08": "Agriculture, forestry, fisheries and veterinary", "081": "Agriculture", "0811": "Crop and livestock production",
    "0812": "Horticulture", "082": "Forestry", "0821": "Forestry", "083": "Fisheries", "0831": "Fisheries",
    "084": "Veterinary", "0841": "Veterinary",
    "09": "Health and welfare", "091": "Health", "0911": "Dental studies", "0912": "Medicine",
    "0913": "Nursing and midwifery", "0914": "Medical diagnostic and treatment technology",
    "0915": "Therapy and rehabilitation", "0916": "Pharmacy", "0917": "Traditional and complementary medicine and therapy",
    "092": "Welfare", "0921": "Care of the elderly and of disabled adults", "0922": "Child care and youth services",
    "0923": "Social work and counselling",
    "10": "Services", "101": "Personal services", "1011": "Domestic services", "1012": "Hair and beauty services",
    "1013": "Hotel, restaurants and catering", "1014": "Sports", "1015": "Travel, tourism and leisure",
    "102": "Hygiene and occupational health services", "1021": "Community sanitation",
    "1022": "Occupational health and safety", "103": "Security services", "1031": "Military and defence",
    "1032": "Protection of persons and property", "104": "Transport services", "1041": "Transport services",
}

# Indian names -> codes. Longest alias wins; a name may map to several codes.
ALIASES = {
    # streams and broad groupings
    "commerce": ["041"], "business": ["041"], "business administration": ["041"], "management": ["041"],
    "management studies": ["041"], "engineering": ["07", "061"], "technology": ["07", "061"],
    "science": ["05"], "sciences": ["05"], "natural sciences": ["05"], "stem": ["05", "06", "07"],
    "arts": ["02", "031"], "humanities": ["022", "023"], "humanities and social sciences": ["02", "03"],
    "liberal arts": ["02", "03"], "social sciences": ["031"], "life sciences": ["051"],
    "circuit branches": ["061", "0713", "0714"], "circuital branches": ["061", "0713", "0714"],
    "quantitative": ["0541", "0542", "0311"],
    # commerce and business
    "accounting": ["0411"], "accountancy": ["0411"], "accounting and finance": ["0411", "0412"], "taxation": ["0411"],
    "finance": ["0412"], "banking": ["0412"], "insurance": ["0412"], "banking and insurance": ["0412"],
    "financial markets": ["0412"], "marketing": ["0414"], "advertising": ["0414"], "human resources": ["0413"],
    "human resource management": ["0413"], "hr": ["0413"], "operations": ["0413"], "international business": ["041"],
    "business analytics": ["0413", "0542"], "retail": ["0416"], "law": ["0421"], "legal studies": ["0421"],
    # social sciences and humanities
    "economics": ["0311"], "econometrics": ["0311", "0542"], "political science": ["0312"], "public policy": ["0312"],
    "international relations": ["0312"], "psychology": ["0313"], "sociology": ["0314"], "anthropology": ["0314"],
    "history": ["0222"], "archaeology": ["0222"], "philosophy": ["0223"], "english": ["0232"],
    "english literature": ["0232"], "literature": ["0232"], "linguistics": ["0232"], "languages": ["023"],
    "journalism": ["0321"], "mass communication": ["0321"], "media studies": ["0211", "0321"], "geography": ["0532", "0314"],
    "design": ["0212"], "fashion design": ["0212"], "product design": ["0212"], "communication design": ["0211"],
    "fine arts": ["0213"], "music": ["0215"], "education": ["011"],
    # sciences and maths
    "mathematics": ["0541"], "maths": ["0541"], "math": ["0541"], "applied mathematics": ["0541"],
    "statistics": ["0542"], "data science": ["0542", "0613"], "physics": ["0533"], "chemistry": ["0531"],
    "biology": ["0511"], "zoology": ["0511"], "botany": ["0511"], "microbiology": ["0511"], "biochemistry": ["0512"],
    "biotechnology": ["0512"], "bioscience": ["051"], "biological sciences": ["051"], "environmental science": ["0521"],
    "geology": ["0532"], "earth sciences": ["0532"], "agriculture": ["081"],
    # ICT and engineering (Indian branch names)
    "computer science": ["0613"], "computer science and engineering": ["0613"], "computer engineering": ["0613", "0714"],
    "cse": ["0613"], "cs": ["0613"], "computer applications": ["0613"], "information technology": ["0612", "0613"],
    "it": ["0612", "0613"], "artificial intelligence": ["0613"], "artificial intelligence and data science": ["0613", "0542"],
    "ai&ds": ["0613", "0542"], "ai and ds": ["0613", "0542"], "mathematics and computing": ["0541", "0613"],
    "maths and computing": ["0541", "0613"], "math and computing": ["0541", "0613"], "mnc": ["0541", "0613"],
    "electronics and electrical communication engineering": ["0714"], "electronics and electrical communication": ["0714"],
    "electronics and communication engineering": ["0714"], "electronics and communication": ["0714"],
    "electronics and telecommunication": ["0714"], "e&ece": ["0714"], "e&ec": ["0714"], "ece": ["0714"], "extc": ["0714"],
    "electronics": ["0714"], "instrumentation": ["0714"], "instrumentation engineering": ["0714"], "ie&i": ["0714"],
    "electrical engineering": ["0713"], "electrical and electronics engineering": ["0713", "0714"], "electrical": ["0713"],
    "eee": ["0713", "0714"], "ee": ["0713"], "mechanical engineering": ["0715"], "mechanical": ["0715"], "mech": ["0715"],
    "civil engineering": ["0732"], "civil": ["0732"], "chemical engineering": ["0711"], "chemical": ["0711"],
    "aerospace engineering": ["0716"], "aerospace": ["0716"], "aeronautical": ["0716"], "naval architecture": ["0716"],
    "ocean engineering": ["0716"], "metallurgical and materials engineering": ["0715", "0722"], "metallurgy": ["0715"],
    "materials science": ["0722"], "mining": ["0724"], "mining engineering": ["0724"], "petroleum engineering": ["0724"],
    "textile": ["0723"], "food technology": ["0721"], "engineering physics": ["0533", "0719"],
    "industrial engineering": ["0719"], "industrial and systems engineering": ["0719"], "biomedical engineering": ["0719"],
    "architecture": ["0731"], "planning": ["0731"],
    # health and services
    "medicine": ["0912"], "nursing": ["0913"], "pharmacy": ["0916"], "pharmaceutical sciences": ["0916"],
    "dental": ["0911"], "physiotherapy": ["0915"], "public health": ["0914", "0923"], "social work": ["0923"],
    "hotel management": ["1013"], "hospitality": ["1013"], "tourism": ["1015"], "sports science": ["1014"],
}
CASE_SENSITIVE = {"it", "cs", "ee", "hr", "mnc"}   # only as capitals: IT, CS, EE, HR, MNC (not "it", "hr")
_ALL = re.compile(r"\b(all|any) (branch(es)?|disciplines?|departments?|streams?|backgrounds?|fields?|specialisations?|"
                  r"specializations?|majors?)\b|\b(irrespective|regardless) of (branch|discipline|stream|background)|"
                  r"\bany graduate\b|\bfrom any (?:degree|background)\b", re.I)
_CONTEXT = re.compile(r"\b(open to|eligib\w*|students|graduates|candidates|branch(es)?|streams?|disciplines?|"
                      r"departments?|dept|majors?|majoring|specialis\w+|specializ\w+|background|"
                      r"degree (in|of)|graduates? (in|of|from)|students (of|from|in|pursuing)|"
                      r"candidates (from|with|in)|pursuing|(?:hons|honours)\b)|/|\b(b|m)\.?\s?(tech|sc|com|a|e)\b", re.I)


def label(code: str) -> str:
    return ISCED_F.get(code, code)


_SKILL_BEFORE = re.compile(r"\b(knowledge|skills?|understanding|proficien\w*|experience|exposure|familiar\w*|"
                           r"interest(ed)?|passion|aptitude|grasp|strong|good|basic)\b[\w\s,]{0,20}$", re.I)
_SKILL_AFTER = re.compile(r"^\s*(knowledge|skills?|concepts|tools|fundamentals|acumen)\b", re.I)


def _scan(text: str, skip_skill_use: bool = False) -> list[list[str]]:
    """Field aliases in text. With skip_skill_use, a field named as a skill
    ("strong statistics knowledge", "experience in marketing") is not a field
    restriction."""
    found, taken = [], []
    for alias in sorted(ALIASES, key=len, reverse=True):
        upper = alias in CASE_SENSITIVE
        pat = re.escape(alias.upper() if upper else alias)
        for m in re.finditer(rf"(?<![\w&.]){pat}(?![\w&])", text, 0 if upper else re.I):
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue
            taken.append(m.span())
            if skip_skill_use and (_SKILL_BEFORE.search(text[max(0, m.start() - 40):m.start()])
                                   or _SKILL_AFTER.search(text[m.end():m.end() + 20])):
                continue
            found.append(ALIASES[alias])
    return found


def fields_in(sentence: str) -> tuple[list[str], bool]:
    """Fields an eligibility sentence restricts to, and whether it says any field."""
    if _ALL.search(sentence):
        return [], True
    if not _CONTEXT.search(sentence):
        return [], False
    out = []
    for codes in _scan(sentence, skip_skill_use=True):
        out += [c for c in codes if c not in out]
    return out, False


def canonical(text: str | None) -> list[str]:
    """Codes for a profile's field of study ("Accounting and Finance", "E&ECE")."""
    out = []
    for codes in _scan(text or ""):
        out += [c for c in codes if c not in out]
    return out


def covers(required: list[str], mine: list[str]) -> str:
    """pass: one of my fields is the required field or under it.
    unknown: my field is broader than what is required (a B.Com with no stated
    specialisation, for a posting that wants accounting), so check.
    fail: otherwise."""
    if any(m.startswith(r) for r in required for m in mine):
        return "pass"
    if any(r.startswith(m) for r in required for m in mine):
        return "unknown"
    return "fail"


def suggest(text: str, embedder) -> str | None:
    """Closest detailed field by meaning, offered for the user to confirm."""
    if embedder is None or not text:
        return None
    detailed = [c for c in ISCED_F if len(c) == 4]
    try:
        vecs = embedder.embed([text] + [ISCED_F[c] for c in detailed])
    except Exception:  # noqa: BLE001 - Ollama down: no suggestion
        return None
    sims = np.asarray(vecs[1:]) @ np.asarray(vecs[0])
    return detailed[int(np.argmax(sims))]