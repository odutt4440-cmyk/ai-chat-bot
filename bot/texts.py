"""
bot/texts.py — UI text builders for room panels and help messages.
"""
from __future__ import annotations

from typing import Optional

from rooms.registry import get_room_type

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

    gender_line = ""
    if rtype_cfg.get("needs_gender"):
        ga = (room.get("gender_a") or "?").title()
        gb = (room.get("gender_b") or "?").title()
        gender_line = f"\n🎭 A: {ga} · B: {gb}"

    return (
        f"🏠 ROOM `{room['room_id']}`\n\n"
        f"📂 Type: {rtype_label}{gender_line}\n"
        f"👤 Creator: {creator}\n"
        f"👥 Partner: {partner}\n"
        f"💬 Group: {grp}\n"
        f"🔒 Lock: {lock}\n"
        f"📌 Status: {STATUS_LABEL.get(room['status'], room['status'])}\n\n"
        f"💬 Topic: {settings.get('topic', '—')}\n"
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
    lang_label = ("English only" if rtype_cfg["language"] == "english"
                  else "Hinglish (casual)")

    gender_line = ""
    if rtype_cfg.get("needs_gender"):
        ga = (room.get("gender_a") or "?").title()
        gb = (room.get("gender_b") or "?").title()
        gender_line = f"🎭 A: {ga} · B: {gb}\n"

    return (
        f"🤖 AI CONVERSATION ROOM\n\n"
        f"Room: `{room['room_id']}`\n"
        f"Type: {rtype_label}\n"
        f"Status: {STATUS_LABEL.get(room['status'], room['status'])}\n\n"
        f"{gender_line}"
        f"Participant A: {creator}\n"
        f"Participant B: {partner}\n"
        f"Target Group: {grp}\n\n"
        f"Language: {lang_label}\n"
        f"Topic: {settings.get('topic', '—')}\n\n"
        f"_Both participants can START / PAUSE / RESUME / STOP.\n"
        f"STOP then START continues the same discussion._"
    )


def members_text(room: dict, usernames: dict[int, str]) -> str:
    creator = _user_display(usernames, room["creator_id"], "Unknown")
    partner = _user_display(usernames, room.get("partner_id"), "No partner yet")
    return (
        f"👥 **MEMBERS — `{room['room_id']}`**\n\n"
        f"👤 Creator (A): {creator}\n"
        f"👥 Partner (B): {partner}\n\n"
        f"_You can remove the partner. Room will return to 'waiting' "
        f"state and you can invite someone else._"
    )


def confirm_remove_text(room: dict, usernames: dict[int, str]) -> str:
    partner = _user_display(usernames, room.get("partner_id"), "Unknown")
    return (
        f"🚫 **REMOVE PARTNER?**\n\n"
        f"Room: `{room['room_id']}`\n"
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
        f"Room: `{room['room_id']}`\n\n"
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
        f"Room: `{room_id}`\n"
        f"Code: `{code}`\n"
        f"Expires in {ttl_minutes} minutes.\n\n"
        f"Share this link with your partner:\n{link}\n\n"
        f"_Only one partner can accept it._"
    )


def my_rooms_text(rooms: list[dict], uid: int) -> str:
    if not rooms:
        return "👤 **MY ROOMS**\n\nYou have no rooms yet."
    lines = []
    for r in rooms:
        role = "creator" if r["creator_id"] == uid else "partner"
        rtype = get_room_type(r.get("room_type", "logical"))
        status = STATUS_LABEL.get(r["status"], r["status"])
        lines.append(
            f"• `{r['room_id']}` — {rtype['label']} — {status} ({role})")
    return "👤 **MY ROOMS**\n\n" + "\n".join(lines)


def join_text() -> str:
    return (
        "🤝 **JOIN ROOM**\n\n"
        "Ask the room creator for an invitation link, or send the invitation "
        "code as a message here (e.g. `XK29QW83`)."
    )


def _LINK_HELP() -> str:
    return (
        "🔗 **ACCOUNT CONNECTION**\n\n"
        "Telegram phone authorization (OTP + optional 2FA) cannot be done safely "
        "inside a bot chat, so linking happens in a secure terminal session on "
        "the machine running this bot:\n\n"
        "```\npython main.py --link <YOUR_TELEGRAM_USER_ID>\n```\n"
        "Your login code and 2FA password are entered via hidden input (getpass), "
        "never sent to the bot, never logged, and never stored in plaintext. "
        "Only a Fernet-encrypted session string is saved.\n\n"
        "After both participants link, press REFRESH STATUS in the room.\n\n"
        "To unlink: `/disconnect` in this chat."
    )


def help_text() -> str:
    return (
        "❓ **HELP**\n\n"
        "• **CREATE ROOM** — pick a room type (flirting / logical), "
        "invite a partner.\n"
        "• **JOIN ROOM** — accept an invitation code/link as Participant B.\n"
        "• **Account connection** — `/link` for secure terminal authorization. "
        "Both participants must connect before START.\n"
        "• **Group config** — add bot to the target group, creator sends "
        "`/setgroup` there.\n"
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
        "💕 **Flirting Room** — male/female characters, English flirty talk\n"
        "🧠 **Logical Room** — casual Hinglish logical discussion\n\n"
        "➤ Use the buttons below to navigate."
    )
