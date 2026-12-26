"""
ai/language.py — Language guards for AI output (English / Hinglish).
"""
from __future__ import annotations

import re

# Non-Latin scripts: Devanagari, Arabic, CJK, Cyrillic, etc.
_NON_LATIN = re.compile(
    r"[\u0400-\u04FF\u0370-\u03FF\u0590-\u05FF\u0600-\u06FF\u0900-\u097F"
    r"\u0E00-\u0E7F\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF]"
)

# Common Hinglish transliteration markers
_HINGLISH_MARKERS = re.compile(
    r"\b(yaar|kya|kyu|kyun|hai|hain|nahi|nahin|acha|achha|theek|matlab"
    r"|bhai|bro|mujhe|tumhe|karo|karna|kar|raha|rahi|hogaya|ho+ ?gaya"
    r"|chal|chalo|dekh|sun|suno|abhi|kal|aaj|bahut|bohot|thoda|zada|zyada"
    r"|haan|haa|nhi|samjha|samjh|bata|batao|chal+ ?ra)\b",
    re.IGNORECASE,
)


def is_english(text: str) -> bool:
    """True if text is clean English (no non-Latin script, no Hinglish markers)."""
    if not text or not text.strip():
        return False
    if _NON_LATIN.search(text):
        return False
    if _HINGLISH_MARKERS.search(text):
        return False
    return True


def is_hinglish(text: str) -> bool:
    """True if text is readable Roman-script Hinglish (no Devanagari/other scripts)."""
    if not text or not text.strip():
        return False
    if _NON_LATIN.search(text):
        return False
    return True


def similar(a: str, b: str) -> bool:
    """Anti-repetition: Jaccard similarity > 0.7 means too similar."""
    a_w = set(re.findall(r"\w+", a.lower()))
    b_w = set(re.findall(r"\w+", b.lower()))
    if not a_w or not b_w:
        return False
    return len(a_w & b_w) / len(a_w | b_w) > 0.7


def language_ok(text: str, lang: str) -> bool:
    """Dispatch guard by room language."""
    if lang == "english":
        return is_english(text)
    return is_hinglish(text)
