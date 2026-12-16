"""Normalised text with a map back to the original characters.

Quotes are compared after normalisation (NFKC turns PDF ligatures like "ﬁ" into
"fi"; dashes, quotes and spacing are unified; case is folded), but positions
must refer to the original text so a quote can be tied to a page, a section and
the project it sits under. NormText keeps, for every normalised character, the
index of the original character it came from.
"""
import re
import unicodedata

_MAP = {"\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2018": "'", "\u2019": "'", "\u201c": '"',
        "\u201d": '"', "\u2022": " ", "\u25cf": " ", "\u00a0": " ", "\u2023": " ", "\u25aa": " ", "|": " "}


class NormText:
    def __init__(self, text: str):
        self.original = text
        chars, index = [], []
        prev_space = True
        i, n = 0, len(text)
        while i < n:
            ch = text[i]
            if ch == "-" and i + 1 < n and text[i + 1] == "\n":       # word broken across lines by PDF
                chars.append("-")
                index.append(i)
                i += 2
                while i < n and text[i] in " \t":
                    i += 1
                prev_space = False
                continue
            for c in unicodedata.normalize("NFKC", _MAP.get(ch, ch)):
                c = c.lower()
                if c.isspace():
                    if prev_space:
                        continue
                    c, prev_space = " ", True
                else:
                    prev_space = False
                chars.append(c)
                index.append(i)
            i += 1
        while chars and chars[-1] == " ":
            chars.pop()
            index.pop()
        self.text = "".join(chars)
        self.index = index

    def find_all(self, quote: str) -> list[tuple[int, int]]:
        """Original (start, end) of every occurrence of a quote."""
        q = normalise(quote)
        if not q:
            return []
        out, start = [], 0
        while (k := self.text.find(q, start)) != -1:
            out.append((self.index[k], self.index[k + len(q) - 1] + 1))
            start = k + 1
        return out


def normalise(text: str) -> str:
    return NormText(str(text)).text


URL_OR_EMAIL = re.compile(r"(https?://\S+|www\.\S+|\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\b(?:github|linkedin|gitlab)\.com/\S*)", re.I)


def mask_links(text: str) -> str:
    """Blank out URLs and emails (same length) so 'github.com/x' is not read as the skill Git."""
    return URL_OR_EMAIL.sub(lambda m: " " * len(m.group(0)), text)