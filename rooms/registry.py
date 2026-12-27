"""
rooms/registry.py — Room type registry (extensible).

Naya room type add karna ho toh:
  1. ai/personalities.py me 2 personalities likho.
  2. Yahan ROOM_TYPES me entry add karo.
  Bas — menu, panel, language guard sab automatically handle ho jayega.

Language system:
  - Har room ki apni language hoti hai: english | hinglish | mixed.
  - Room settings se cycle hoti hai.
  - AI engine + language guard isi ko follow karte hain.
"""
from __future__ import annotations

from typing import Optional

from ai.personalities import (
    FLIRT_MALE_A, FLIRT_FEMALE_A, FLIRT_MALE_B, FLIRT_FEMALE_B,
    LOGICAL_A, LOGICAL_B,
)

# ---- Language registry -----------------------------------------------------
LANGUAGES = {
    "english": {
        "label": "🇬🇧 English",
        "short": "English",
        "guard": "english",
    },
    "hinglish": {
        "label": "🇮🇳 Hinglish",
        "short": "Hinglish",
        "guard": "hinglish",
    },
    "mixed": {
        "label": "🔀 Mixed (English + Hinglish)",
        "short": "Mixed",
        "guard": "hinglish",
    },
}

LANGUAGE_ORDER = ["english", "hinglish", "mixed"]


def get_language(key: Optional[str]) -> dict:
    return LANGUAGES.get(key or "hinglish", LANGUAGES["hinglish"])


def next_language(current: Optional[str]) -> str:
    cur = current or "hinglish"
    if cur not in LANGUAGE_ORDER:
        return LANGUAGE_ORDER[0]
    return LANGUAGE_ORDER[(LANGUAGE_ORDER.index(cur) + 1) % len(LANGUAGE_ORDER)]


# ---- Room type registry ----------------------------------------------------
ROOM_TYPES = {
    "flirting": {
        "label": "💕 FLIRTING ROOM",
        "description": "Male/female character, flirty talk, tagging each other",
        "needs_gender": True,
        "language": "hinglish",        # default language for this room type
        "style": "success",            # -> enums.ButtonStyle.SUCCESS
        "persona_a": {"male": FLIRT_MALE_A, "female": FLIRT_FEMALE_A},
        "persona_b": {"male": FLIRT_MALE_B, "female": FLIRT_FEMALE_B},
    },
    "logical": {
        "label": "🧠 LOGICAL ROOM",
        "description": "Casual logical discussion, no gender role-play",
        "needs_gender": False,
        "language": "hinglish",
        "style": "primary",
        "persona_a": {"*": LOGICAL_A},
        "persona_b": {"*": LOGICAL_B},
    },
}


def get_room_type(key: str) -> dict:
    """Return room type config, fallback to logical."""
    return ROOM_TYPES.get(key, ROOM_TYPES["logical"])


def persona_for(room_type_key: str, role: str, gender: str) -> str:
    """Pick the right system prompt for (room_type, role, gender)."""
    cfg = get_room_type(room_type_key)
    table = cfg["persona_a"] if role == "A" else cfg["persona_b"]
    if "*" in table:
        return table["*"]
    return table.get(gender, next(iter(table.values())))


def style_for(room_type_key: str):
    """Map string style -> enums.ButtonStyle, with safe fallback."""
    from pyrogram import enums
    mapping = {
        "success": "SUCCESS",
        "primary": "PRIMARY",
        "danger": "DANGER",
        "default": "DEFAULT",
    }
    cfg = get_room_type(room_type_key)
    attr = mapping.get(cfg.get("style", "default"))
    return getattr(enums.ButtonStyle, attr, None) if attr else None
