"""Plain text -> LinkedIn's "little text format" for a post's commentary.

LinkedIn treats | { } @ [ ] ( ) < > # \\ * _ ~ as markup. Unescaped, they can cut
the post short or break it, so every one is escaped with a backslash. Hashtags
(#RAG) become LinkedIn's hashtag template so they still link. @mentions are not
resolved (that needs the person's or company's LinkedIn id), so they are posted
as plain text and the post check says so.
"""
import re

RESERVED = set("|{}@[]()<>#\\*_~")
HASHTAG = re.compile(r"(?<![\w&/])#([A-Za-z][A-Za-z0-9]{0,99})\b")


def escape(text: str) -> str:
    return "".join("\\" + ch if ch in RESERVED else ch for ch in text)


def to_little_text(text: str) -> str:
    out, last = [], 0
    for m in HASHTAG.finditer(text):
        out.append(escape(text[last:m.start()]))
        out.append("{hashtag|\\#|" + m.group(1) + "}")
        last = m.end()
    out.append(escape(text[last:]))
    return "".join(out)


def hashtags(text: str) -> list[str]:
    return HASHTAG.findall(text)