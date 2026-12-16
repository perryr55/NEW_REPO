"""Sentence splitting that does not break on "Rs." or "Dr." or inside numbers."""
import re

_ABBREV = re.compile(r"\b(Rs|Dr|Prof|Mr|Mrs|Ms|No|approx|e\.g|i\.e|vs|etc|Inc|Ltd|Co|St|Jr|Sr)\.", re.I)
_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_MARK = "\u2063"   # invisible separator used as a temporary stand-in for the protected full stop


def sentences(text: str) -> list[str]:
    protected = _ABBREV.sub(lambda m: m.group(0)[:-1] + _MARK, text)
    return [s.replace(_MARK, ".").strip() for s in _SPLIT.split(protected) if s.strip()]