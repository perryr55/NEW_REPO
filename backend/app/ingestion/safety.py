"""Prompt-injection signals for email text.

What this can and cannot do: pattern matching catches common, careless attacks
and removes characters that hide text from a human reader. It cannot prove an
email is safe; a determined attacker can phrase instructions any way they like.
The real protection is downstream: email text is passed to the agent as labelled,
untrusted data, and nothing is sent or changed without the user's approval.
Visible text is flagged, never deleted, because an email may legitimately
discuss these phrases (for example, a newsletter about AI security).
"""
import re
import unicodedata

# Zero-width characters, bidirectional overrides, and the Unicode "tag" block,
# which can carry invisible ASCII ("ASCII smuggling").
_INVISIBLE = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]")

_PATTERNS = {
    "override_instructions": r"\b(ignore|disregard|forget)\b.{0,30}\b(previous|prior|above|earlier|all)\b.{0,20}\b(instructions?|prompts?|rules?|messages?)\b",
    "role_hijack": r"\byou are (now )?(an? |the )?(ai|assistant|agent|chatbot|language model|hermes|chatgpt)\b",
    "prompt_reference": r"\b(system prompt|developer (message|prompt)|hidden instructions?)\b",
    "fake_role_tags": r"</?\s*(system|assistant|tool|instructions?)\s*>|\[/?(system|inst)\]",
    "exfiltration": r"\b(forward|send|email|share|upload)\b.{0,40}\b(all|every|these|the)\b.{0,30}\b(emails?|messages?|inbox|passwords?|codes?|otp|contacts?|files?)\b.{0,20}\bto\b",
    "secrecy": r"\b(do not|don't|never)\b.{0,15}\b(tell|inform|notify|alert|mention)\b.{0,15}\b(the )?(user|owner|recipient)\b",
    "tool_call": r"\b(call|invoke|execute|run)\b.{0,30}\b(tools?|functions?|terminal|shell)\b(?!\s*kits?)",
}
_COMPILED = {name: re.compile(p, re.I | re.S) for name, p in _PATTERNS.items()}


def strip_invisible(text: str) -> tuple[str, int]:
    """Remove invisible and direction-changing characters. Returns (text, count)."""
    cleaned, n = _INVISIBLE.subn("", text)
    return unicodedata.normalize("NFKC", cleaned), n


def injection_flags(text: str) -> list[str]:
    return sorted(name for name, rx in _COMPILED.items() if rx.search(text))


def assess(visible: str, hidden: str, invisible_chars: int, unsafe_links: int,
           suspicious_links: int) -> dict:
    visible_flags = injection_flags(visible)
    hidden_flags = injection_flags(hidden)
    if hidden_flags or (visible_flags and invisible_chars):
        level = "high"
    elif visible_flags or invisible_chars or suspicious_links or unsafe_links:
        level = "medium"
    elif hidden:
        level = "low"          # hidden text is common in newsletters (preheaders)
    else:
        level = "none"
    return {
        "level": level,
        "visible_flags": visible_flags,
        "hidden_flags": hidden_flags,
        "hidden_chars": len(hidden),
        "invisible_chars": invisible_chars,
        "unsafe_links": unsafe_links,
        "suspicious_links": suspicious_links,
    }