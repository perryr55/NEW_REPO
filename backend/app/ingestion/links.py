"""Hyperlinks: kept out of the search text, stored as structured data.

Long tracking URLs are noise for BM25 and embeddings, so the searchable text keeps
only the anchor text ("Apply here") or "[link: domain]". The full URLs go to the
links table, where the agent and the dashboard can show them with their domain.
"""
import re
from urllib.parse import urlsplit

URL_RE = re.compile(r"""https?://[^\s<>"'\])]+""", re.I)
_SAFE_SCHEMES = {"http", "https", "mailto"}
_DOMAINISH = re.compile(r"^(https?://)?(www\.)?[a-z0-9-]+(\.[a-z0-9-]+)+(/\S*)?$", re.I)
MAX_LINKS = 50


def domain_of(url: str) -> str:
    if url.lower().startswith("mailto:"):
        return url.split("@")[-1].split("?")[0].lower()
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def is_safe_scheme(url: str) -> bool:
    return urlsplit(url.strip()).scheme.lower() in _SAFE_SCHEMES


def looks_suspicious(anchor: str, url: str) -> bool:
    """True when the visible text shows one domain but the link goes to another,
    a common phishing pattern, e.g. text 'paypal.com' linking to 'evil.example'."""
    text = anchor.strip()
    if not _DOMAINISH.match(text):
        return False
    shown = domain_of(text if "://" in text else f"https://{text}")
    real = domain_of(url)
    return bool(shown and real) and not (real == shown or real.endswith("." + shown))


def make_link(anchor: str, url: str) -> dict:
    url = url.strip()
    anchor = " ".join(anchor.split())
    return {"anchor": anchor, "url": url, "domain": domain_of(url),
            "suspicious": int(looks_suspicious(anchor, url))}


def _split_trailing(url: str) -> tuple[str, str]:
    """A sentence's full stop or comma right after a URL is not part of it."""
    core = url.rstrip(".,;:!?")
    return core, url[len(core):]


def links_from_plain(text: str) -> list[dict]:
    return [make_link("", _split_trailing(m.group(0))[0]) for m in URL_RE.finditer(text)]


def replace_urls_with_domains(text: str) -> str:
    def repl(m):
        url, trailing = _split_trailing(m.group(0))
        return f"[link: {domain_of(url)}]{trailing}"
    return URL_RE.sub(repl, text)


def dedupe(links: list[dict]) -> list[dict]:
    seen, out = set(), []
    for link in links:
        key = (link["url"], link["anchor"])
        if key not in seen:
            seen.add(key)
            out.append(link)
    return out[:MAX_LINKS]