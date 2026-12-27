"""
bot/texts.py — UI text builders for room panels and help messages.
(Updated: Dynamic language label, room_id & group_id hidden, Topic hidden in flirting)
"""
from __future__ import annotations

from typing import Optional

from rooms.registry import get_language, get_room_type

STATUS_LABEL = {
    "waiting": "Waiting for partner",
    "linking": "Accounts linking",
    "config": "Configure target group",
    "ready": "READY",
    "active": "ACTIVE",
    "paused": "PAUSED",
    "stopped": "Stopped",
    "cancelled": "Cancelled",
}


def _user_display(usernames: dict[int, str], uid: Optional[int],
                  fallback: str = "Waiting") -> str:
    if not uid:
        return fallback
    un = usernames.get(uid)
    return f"@{un}" if un else str(uid)


def room_status_text(room: dict, settings: dict,
                     usernames: dict[int, str]) -> str:
    creator = _user_display(usernames, room["creator_id"])
    partner = _user_display(usernames, room.get("partner_id"))
    grp = "Configured ✅" if room.get("group_id") else "Not Configured ❌"
    lock = "🔒 Locked" if room.get("locked") else "🔓 Unlocked"

    rtype_cfg = get_room_type(room.get("room_type", "logical"))
    rtype_label = rtype_cfg["label"]
    lang_cfg = get_language(room.get("language"))

    gender_line = ""
    topic_line = ""
    if rtype_cfg.get("needs_gender"):
        ga = (room.get("gender_a") or "?").title()
        gb = (room.get("gender_b") or "?").title()
        gender_line = f"\n🎭 A: {ga} · B: {gb}"
    else:
        topic_line = f"💬 Topic: {settings.get('topic', '—')}\n"

    return (
        f"🏠 **ROOM**\n\n"
        f"📂 Type: {rtype_label}{gender_line}\n"
        f"🌐 Language: {lang_cfg['label']}\n"
        f"👤 Creator: {creator}\n"
        f"👥 Partner: {partner}\n"
        f"💬 Group: {grp}\n"
        f"🔒 Lock: {lock}\n"
        f"📌 Status: {STATUS_LABEL.get(room['status'], room['status'])}\n\n"
        f"{topic_line}"
        f"⏱️ Interval: {settings.get('interval', '-')}s · "
        f"✉️ Max: {settings.get('max_messages', '-')}\n"
        f"⌛ Session: {settings.get('session_minutes', '-')}min · "
        f"🚦 Daily: {settings.get('daily_limit', '-')}"
    )


def control_panel_text(room: dict, settings: dict,
                       usernames: dict[int, str]) -> str:
    creator = _user_display(usernames, room["creator_id"])
    partner = _user_display(usernames, room.get("partner_id"))
    grp = "Verified ✅" if room.get("group_id") else "Not set ❌"

    rtype_cfg = get_room_type(room.get("room_type", "logical"))
    rtype_label = rtype_cfg["label"]
    lang_cfg = get_language(room.get("language"))

    gender_line = ""
    topic_line = ""
    if rtype_cfg.get("needs_gender"):
        ga = (room.get("gender_a") or "?").title()
        gb = (room.get("gender_b") or "?").title()
        gender_line = f"🎭 A: {ga} · B: {gb}\n"
    else:
        topic_line = f"💬 Topic: {settings.get('topic', '—')}\n"

    return (
        f"🤖 **AI CONVERSATION ROOM**\n\n"
        f"Type: {rtype_label}\n"
        f"Status: {STATUS_LABEL.get(room['status'], room['status'])}\n\n"
        f"{gender_line}"
        f"Participant A: {creator}\n"
        f"Participant B: {partner}\n"
        f"Target Group: {grp}\n\n"
        f"Language: {lang_cfg['label']}\n"
        f"{topic_line}\n"
        f"_Both participants can START / PAUSE / RESUME / STOP.\n"
        f"STOP then START continues the same discussion._"
    )


def members_text(room: dict, usernames: dict[int, str]) -> str:
    creator = _user_display(usernames, room["creator_id"], "Unknown")
    partner = _user_display(usernames, room.get("partner_id"), "No partner yet")
    return (
        f"👥 **MEMBERS**\n\n"
        f"👤 Creator (A): {creator}\n"
        f"👥 Partner (B): {partner}\n\n"
        f"_You can remove the partner. Room will return to 'waiting' "
        f"state and you can invite someone else._"
    )


def confirm_remove_text(room: dict, usernames: dict[int, str]) -> str:
    partner = _user_display(usernames, room.get("partner_id"), "Unknown")
    return (
        f"🚫 **REMOVE PARTNER?**\n\n"
        f"Partner: {partner}\n\n"
        f"This will:\n"
        f"• Remove the partner from this room\n"
        f"• Reset room to 'waiting' state\n"
        f"• Clear group config and conversation history\n"
        f"• Allow you to invite a new partner\n\n"
        f"Are you sure?"
    )


def confirm_close_text(room: dict) -> str:
    return (
        f"🗑️ **CLOSE ROOM?**\n\n"
        f"This will:\n"
        f"• Stop any active conversation\n"
        f"• Permanently close this room\n"
        f"• Clear conversation history\n"
        f"• Remove from My Rooms\n\n"
        f"You'll be able to create a new room after closing.\n\n"
        f"Are you sure?"
    )


def invite_text(room_id: str, code: str, link: str, ttl_minutes: int) -> str:
    return (
        f"📨 **INVITATION CREATED**\n\n"
        f"Code: `{code}`\n"
        f"Expires in {ttl_minutes} minutes.\n\n"
        f"Share this link with your partner:\n{link}\n\n"
        f"_Only one partner can accept it._"
    )


def my_rooms_header() -> str:
    return "👤 **MY ROOMS**\n\nSelect a room to open its panel:"


def join_text() -> str:
    return (
        "🤝 **JOIN ROOM**\n\n"
        "Ask the room creator for an invitation link, or send the invitation "
        "code as a message here (e.g. `XK29QW83`)."
    )


def _LINK_HELP() -> str:
    return (
        "🔗 **ACCOUNT CONNECTION**\n\n"
        "Account linking happens right here in this chat, step by step:\n\n"
        "1. Send your phone number in international format "
        "(e.g. `+919876543210`).\n"
        "2. Telegram sends you a login code — send that code here.\n"
        "3. If two-step verification is enabled, send your 2FA password.\n\n"
        "Your session is Fernet-encrypted before saving to MongoDB. "
        "OTP/2FA are never stored in plaintext.\n\n"
        "After connecting, you can use this account in rooms.\n"
        "To unlink: press 🔌 DISCONNECT in the main menu."
    )


def help_text() -> str:
    return (
        "❓ **HELP**\n\n"
        "• **CREATE ROOM** — pick type (flirting / logical) → gender (if flirting) "
        "→ language (English / Hinglish / Mixed) → invite partner.\n"
        "• **JOIN ROOM** — accept an invitation code/link as Participant B.\n"
        "• **CONNECT ACCOUNT** — button in main menu. Connects your Telegram "
        "account right here in chat (phone → OTP → optional 2FA). "
        "Both participants must connect before START.\n"
        "• **DISCONNECT** — button in main menu to remove your session.\n"
        "• **Group config** — press ADD GROUP, send the group link / "
        "@username / chat ID in DM. **The bot does NOT need to be in the group** "
        "— verification happens via participant accounts.\n"
        "• **Language** — change anytime from room panel → 🌐 LANGUAGE.\n"
        "• **START / PAUSE / RESUME / STOP** — both participants can use these.\n"
        "• **STOP → START** continues the same discussion (history kept).\n"
        "• **Manual replies** in the group are picked up naturally by the AI.\n"
        "• **INVITE / REMOVE PARTNER / CLOSE ROOM** — creator only.\n"
        "• **One active room per user** — close the current room before "
        "creating a new one.\n\n"
        "Sessions are Fernet-encrypted at rest."
    )


def start_text() -> str:
    return (
        "🤖 **AI CONVERSATION ROOMS**\n\n"
        "Create a room, invite your partner, connect your accounts, and let "
        "the AI talk for you.\n\n"
        "💕 **Flirting Room** — male/female characters, flirty talk\n"
        "🧠 **Logical Room** — casual logical discussion\n"
        "🌐 **Language** — English / Hinglish / Mixed (choose per room)\n\n"
        "➤ First time? Press 🔗 **CONNECT ACCOUNT** to link your Telegram "
        "account (phone → OTP → 2FA right here in chat).\n"
        "➤ Use the buttons below to navigate."
    )
