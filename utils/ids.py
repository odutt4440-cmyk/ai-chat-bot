"""
utils/ids.py — Room and invitation ID generators.
"""
import random

ROOM_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def gen_room_id() -> str:
    suffix = "".join(random.choice(ROOM_ALPHABET) for _ in range(4))
    return f"AURA-{suffix}"


def gen_invite_code() -> str:
    return "".join(random.choice(ROOM_ALPHABET) for _ in range(8))
