"""Read the CV the user chose, keep a private copy, and nothing else.

The path comes through the model, which an email could have steered, so it is
checked: inside an allowed folder (Downloads, Documents, Desktop, data/cv by
default) after resolving symlinks, a CV file type, under 5 MB and 10 pages.
The file is then copied into backend/data/cv (git-ignored) and every later
step uses its document id, never a path. Phone numbers are removed before the
text is stored or shown to the model, since nothing here needs them.
"""
import hashlib
import re
import shutil
import unicodedata
from pathlib import Path

from app.core import config


class CVError(ValueError):
    pass


def _allowed(path: Path) -> bool:
    for root in config.CV_ALLOWED_DIRS:
        try:
            path.relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


_PHONE = re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{2,5}\)?[\s-]?)?\d{3,5}[\s-]?\d{4,5}(?!\d)")


def redact(text: str) -> str:
    return _PHONE.sub(lambda m: "[phone]" if len(re.sub(r"\D", "", m.group(0))) >= 10 else m.group(0), text)


def clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 200:
        raise CVError("Very little text came out of this file. If it is a scanned PDF, paste the text instead.")
    return redact(text)[: config.MAX_CV_CHARS]


def read_cv_file(path_str: str) -> dict:
    path = Path(path_str).expanduser().resolve()
    if path.suffix.lower() not in config.CV_EXTENSIONS:
        raise CVError(f"Only {', '.join(sorted(config.CV_EXTENSIONS))} files are accepted.")
    if not _allowed(path):
        raise CVError("For safety the CV must be in Downloads, Documents, Desktop or backend/data/cv. "
                      "Move it there, or paste the text instead.")
    if not path.is_file():
        raise CVError(f"No file at {path}.")
    if path.stat().st_size > config.MAX_CV_BYTES:
        raise CVError("The file is larger than 5 MB; that is unlikely to be a CV.")
    suffix = path.suffix.lower()
    pages = []
    if suffix == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        if len(reader.pages) > config.MAX_CV_PAGES:
            raise CVError(f"The PDF has {len(reader.pages)} pages; a CV should have at most {config.MAX_CV_PAGES}.")
        pages = [p.extract_text() or "" for p in reader.pages]
    elif suffix == ".docx":
        import docx
        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            parts += [" | ".join(c.text for c in row.cells) for row in table.rows]
        pages = ["\n".join(parts)]
    else:
        pages = [path.read_text(errors="replace")]
    cleaned = [clean(p) if len(p.strip()) >= 200 else redact(p.strip()) for p in pages]
    text, starts = "", []
    for p in cleaned:
        starts.append(len(text) + (2 if text else 0))
        text = f"{text}\n\n{p}" if text else p
    text = clean(text)
    digest = sha(text)
    config.CV_STORE.mkdir(parents=True, exist_ok=True)
    stored = config.CV_STORE / f"{digest[:16]}{suffix}"
    if path != stored.resolve():
        shutil.copyfile(path, stored)
    return {"text": text, "filename": path.name, "stored_path": str(stored), "page_starts": starts or [0]}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_GITHUB = re.compile(r"github\.com/([A-Za-z0-9-]{1,39})(?:/([A-Za-z0-9_.-]+))?", re.I)
_LINKEDIN = re.compile(r"linkedin\.com/in/[A-Za-z0-9_-]+", re.I)
_CGPA = re.compile(r"\b(?:cgpa|gpa|cpi)\b[^0-9]{0,15}(\d{1,2}(?:\.\d{1,2})?)\s*(?:/\s*(10|4(?:\.0)?))?", re.I)


def hints(text: str) -> dict:
    """Facts found by code; the model's extraction should agree with them."""
    gh = _GITHUB.findall(text)
    return {
        "emails": sorted(set(_EMAIL.findall(text)))[:3],
        "github_users": sorted({u for u, _ in gh if u.lower() not in {"orgs", "features", "topics"}})[:3],
        "github_repos": sorted({f"https://github.com/{u}/{r}" for u, r in gh if r})[:20],
        "linkedin": sorted({"https://www." + m.lower() for m in _LINKEDIN.findall(text)})[:1],
        "cgpa_mentions": [{"value": float(v), "scale": float(s) if s else None} for v, s in _CGPA.findall(text)][:3],
    }