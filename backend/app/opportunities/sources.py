"""Where an opportunity came from: job boards, job-posting URLs and their ids.

A job id is only comparable within its own namespace: two LinkedIn ids that
differ are two postings, but a LinkedIn id and a company requisition id are
simply different identifiers for possibly the same role.
"""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

JOB_BOARD_DOMAINS = {
    "linkedin.com": "linkedin", "internshala.com": "internshala", "unstop.com": "unstop",
    "wellfound.com": "wellfound", "angel.co": "wellfound", "naukri.com": "naukri",
    "indeed.com": "indeed", "glassdoor.com": "glassdoor", "instahyre.com": "instahyre",
    "cutshort.io": "cutshort", "hirist.tech": "hirist", "iimjobs.com": "iimjobs",
}

JOB_URL_PATTERNS = [
    ("linkedin", re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[\w%-]*?-)?(\d{6,})", re.I)),
    ("internshala", re.compile(r"internshala\.com/(?:internship|job)/detail/([\w-]+)", re.I)),
    ("unstop", re.compile(r"unstop\.com/(?:jobs|internships|o)/([\w-]+)", re.I)),
    ("wellfound", re.compile(r"(?:wellfound\.com|angel\.co)/(?:jobs|l)/([\w-]+)", re.I)),
    ("naukri", re.compile(r"naukri\.com/job-listings-([\w-]+)", re.I)),
    ("greenhouse", re.compile(r"greenhouse\.io/([\w-]+)/jobs/(\d+)", re.I)),
    ("lever", re.compile(r"jobs\.lever\.co/([\w-]+)/([\w-]+)", re.I)),
    ("workday", re.compile(r"myworkdayjobs\.com/.*?_(R?-?\d{4,})", re.I)),
]

_TRACKING = re.compile(r"^(utm_\w+|trk\w*|ref\w*|tracking\w*|lipi|midToken|midSig|eid|otpToken|"
                       r"trackingId|refId|fbclid|gclid|mc_\w+|_hs\w+|si)$", re.I)


def domain_root(address_or_host: str) -> str:
    host = address_or_host.split("@")[-1].lower().strip(">")
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in {"co", "ac", "org", "gov", "edu"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def board_of(address: str | None) -> str | None:
    return JOB_BOARD_DOMAINS.get(domain_root(address)) if address else None


def job_key(url: str) -> str | None:
    for ns, rx in JOB_URL_PATTERNS:
        m = rx.search(url)
        if m:
            return f"{ns}:{':'.join(g.lower() for g in m.groups())}"
    return None


def canonical_url(url: str) -> str:
    p = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _TRACKING.match(k)]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), urlencode(query), ""))