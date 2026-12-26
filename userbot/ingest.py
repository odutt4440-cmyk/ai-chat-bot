"""
userbot/ingest.py — Ingest group messages into room history.

Third-person tag handling:
  Agar koi outsider participant ko @tag kare, toh usko "system" role me
  history me daal dete hain — AI usko context samajh ke familiar reply dega,
  phir conversation wapas apne partner pe le aayega.
"""
from __future__ import annotations

import logging

from telethon import events

log = logging.getLogger("rooms.ingest")


def attach_ingest_handler(client, manager) -> None:
    """Attach NewMessage handler to a Telethon client."""
    client.add_event_handler(
        lambda event: _on_group_message(event, manager),
        events.NewMessage(chats=None),
    )


async def _on_group_message(event: events.NewMessage.Event, manager) -> None:
    if event.out:
        return
    chat_id = event.chat_id
    sender_id = event.sender_id
    if sender_id is None or not event.message.raw_text:
        return

    db = manager.db
    async with manager._group_msg_lock:
        for room in await db.all_active_rooms():
            if room["group_id"] != chat_id:
                continue
            creator = room["creator_id"]
            partner = room["partner_id"] or 0
            text = event.message.raw_text

            # ---- third person ----
            if sender_id not in (creator, partner):
                c_un = (await db.get_username(creator)) or ""
                p_un = (await db.get_username(partner)) or ""
                if (c_un and f"@{c_un}" in text) or (p_un and f"@{p_un}" in text):
                    if await db.seen_before(room["room_id"], event.message.id):
                        continue
                    await db.mark_seen(room["room_id"], event.message.id)
                    sender_un = event.sender.username if event.sender else str(sender_id)
                    await db.add_history(
                        room["room_id"], "system",
                        f"[THIRD_PERSON] @{sender_un} said: {text}\n"
                        f"Reply in a friendly, familiar way like a real friend "
                        f"would, then bring the conversation back to your partner.",
                        event.message.id,
                    )
                continue

            # ---- participant ----
            if await db.seen_before(room["room_id"], event.message.id):
                continue
            await db.mark_seen(room["room_id"], event.message.id)
            role = "A" if sender_id == creator else "B"
            await db.add_history(room["room_id"], role, text, event.message.id)
