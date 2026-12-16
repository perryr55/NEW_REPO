"""HTML email -> the text a person actually sees, plus links and hidden text.

Hidden elements (display:none, visibility:hidden, font-size:0, opacity:0, the
`hidden` attribute) are a known way to plant instructions for an AI that the
reader never sees. Their text is kept apart: it is not indexed, but it is
checked for injection patterns. Comments, <script>, <style> and <head> are dropped.
"""
import re
from html.parser import HTMLParser

from app.ingestion.links import is_safe_scheme, make_link

_BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6",
          "table", "section", "article", "header", "footer", "ul", "ol", "blockquote"}
_VOID = {"br", "img", "hr", "meta", "link", "input", "area", "base", "col", "embed",
         "source", "track", "wbr"}
_KIND = {"h1": "h1", "h2": "h2", "h3": "h3", "h4": "h4", "li": "li"}
_DROP = {"script", "style", "head", "title", "noscript", "template"}
_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d]*[1-9])"
    r"|opacity\s*:\s*0(?![.\d]*[1-9])|max-height\s*:\s*0(?![.\d]*[1-9])", re.I)


class _Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.visible: list[str] = []
        self.hidden: list[str] = []
        self.links: list[dict] = []
        self.unsafe_links = 0
        self._stack: list[tuple[str, bool]] = []   # (tag, hides its content)
        self._anchor: dict | None = None
        self.blocks: list[dict] = []                # visible layout: headings, paragraphs, list items
        self._block: tuple[str, list[str]] | None = None

    def _flush(self, start: str | None = None):
        if self._block is not None:
            text = " ".join("".join(self._block[1]).split())
            if text and len(self.blocks) < 3000:
                self.blocks.append({"k": self._block[0], "text": text[:3000]})
        self._block = (_KIND.get(start, "p"), []) if start else None

    def _hidden_now(self) -> bool:
        return any(h for _, h in self._stack)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        hides = tag in _DROP or "hidden" in a or bool(_HIDDEN_STYLE.search(a.get("style") or ""))
        if tag in _BLOCK and not self._hidden_now():
            self.visible.append("\n")
            self._flush(tag)
        if tag == "a" and a.get("href"):
            self._anchor = {"href": a["href"], "text": [], "hidden": self._hidden_now() or hides}
        if tag not in _VOID:
            self._stack.append((tag, hides))

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK and not self._hidden_now():
            self.visible.append("\n")
            self._flush("p")

    def handle_endtag(self, tag):
        if tag == "a" and self._anchor is not None:
            href = self._anchor["href"]
            if is_safe_scheme(href):
                if not self._anchor["hidden"]:
                    self.links.append(make_link("".join(self._anchor["text"]), href))
            else:
                self.unsafe_links += 1                   # javascript:, data:, etc.
            self._anchor = None
        for i in range(len(self._stack) - 1, -1, -1):    # tolerate badly nested HTML
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break
        if tag in _BLOCK and not self._hidden_now():
            self.visible.append("\n")
            self._flush()

    def handle_data(self, data):
        if any(t in _DROP for t, _ in self._stack):
            return
        if self._hidden_now():
            self.hidden.append(data)
            return
        self.visible.append(data)
        if self._block is None:
            self._block = ("p", [])
        self._block[1].append(data)
        if self._anchor is not None:
            self._anchor["text"].append(data)


def extract_html(html: str) -> dict:
    p = _Extractor()
    p.feed(html)
    p.close()
    p._flush()
    return {
        "blocks": p.blocks,
        "visible": "".join(p.visible),
        "hidden": " ".join(" ".join(p.hidden).split()),
        "links": p.links,
        "unsafe_links": p.unsafe_links,
    }