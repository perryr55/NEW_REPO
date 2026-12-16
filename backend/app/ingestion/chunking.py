"""Split text into chunks for search.

Paragraph-aware: chunks end at blank lines where possible, so a sentence about a
deadline is not cut in half. A small overlap carries the end of one chunk into
the next. Short texts (most emails) stay as a single chunk.
Sizes are in characters; roughly 4 characters per English token.
"""

MAX_CHARS = 1600   # about 400 tokens
OVERLAP = 200      # about 50 tokens


def _hard_split(text: str, size: int) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)]


def chunk_text(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    pieces: list[str] = []
    for para in text.split("\n\n"):
        para = para.strip()
        if para:
            pieces.extend(_hard_split(para, max_chars) if len(para) > max_chars else [para])

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        candidate = f"{current}\n\n{piece}" if current else piece
        if len(candidate) <= max_chars:
            current = candidate
            continue
        chunks.append(current)
        tail = current[-overlap:] if overlap else ""
        current = f"{tail}\n\n{piece}" if tail and len(tail) + len(piece) + 2 <= max_chars else piece
    if current:
        chunks.append(current)
    return chunks