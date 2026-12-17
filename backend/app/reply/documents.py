"""Files in your mail, grouped into versions. A newer email does not mean a
newer document: versions are ordered by explicit markers in the name (v2,
final, revised, a date) first and by time only when the name says nothing."""
import re

from app.retrieval.temporal import fmt

_VER = re.compile(r"(?:[\s_-]*(?:v(?:er(?:sion)?)?\s*\d+(?:\.\d+)?|final|revised|updated|latest|new|copy|\(\d+\)|\d{4}[-_]?\d{2}[-_]?\d{2}|\d{1,2}[-_]\d{1,2}[-_]\d{2,4}))+$", re.I)


def stem(filename: str) -> str:
    base = re.sub(r"\.[a-z0-9]{2,5}$", "", filename.lower())
    return re.sub(r"[\s_-]+", " ", _VER.sub("", base)).strip()


def _rank(filename: str) -> tuple:
    f = filename.lower()
    v = re.search(r"v(?:er(?:sion)?)?\s*(\d+(?:\.\d+)?)", f)
    return (1 if "final" in f else 0, float(v.group(1)) if v else 0.0, 1 if re.search(r"revised|updated|latest", f) else 0)


def find(conn, query: str = "", limit: int = 10) -> list[dict]:
    words = [w for w in query.lower().split() if len(w) > 1]
    groups: dict[str, list] = {}
    for r in conn.execute("SELECT a.filename, a.mime_type, a.size, m.internal_ts, m.is_sent, m.sender, m.subject, m.thread_id "
                          "FROM attachments a JOIN messages m ON m.id=a.message_id ORDER BY m.internal_ts"):
        hay = f"{r['filename']} {r['subject']}".lower()
        if words and not all(w in hay for w in words):
            continue
        groups.setdefault(stem(r["filename"]), []).append(r)
    out = []
    for key, rows in groups.items():
        versions = sorted(rows, key=lambda r: (_rank(r["filename"]), r["internal_ts"]), reverse=True)
        out.append({"document": key, "latest": versions[0]["filename"],
                    "why_latest": "named as a later version" if _rank(versions[0]["filename"]) > (0, 0.0, 0) else "most recent email",
                    "versions": [{"filename": v["filename"], "date": fmt(v["internal_ts"]), "from": "you" if v["is_sent"] else v["sender"],
                                  "subject": v["subject"], "thread_id": v["thread_id"], "size": v["size"]} for v in versions[:6]]})
    return sorted(out, key=lambda d: d["versions"][0]["date"], reverse=True)[:limit]
