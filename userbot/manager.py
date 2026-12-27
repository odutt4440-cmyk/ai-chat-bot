"""
userbot/manager.py — Telethon userbot client manager.
(Updated: reply_to support for proper quote/reply)
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Optional

from cryptography.fernet import InvalidToken
from telethon import TelegramClient, events
from telethon.errors import AuthKeyUnregisteredError, FloodWaitError
from telethon.sessions import StringSession

from config import CFG
from database.mongo import Database
from userbot.ingest import attach_ingest_handler

log = logging.getLogger("rooms.userbot")


class UserbotManager:
    """Runs one Telethon client per connected (authorized) user account."""

    def __init__(self, db: Database):
        self.db = db
        self.clients: dict[int, TelegramClient] = {}
        self._group_msg_lock = asyncio.Lock()

    async def start_all(self) -> None:
        if not CFG.fernet:
            log.warning(
                "SESSION_ENCRYPTION_KEY missing — stored sessions cannot be decrypted.")
            return
        for uid in await self.db.all_session_user_ids():
            try:
                await self.start_client(uid)
            except InvalidToken:
                log.error("Cannot decrypt session for user %s (wrong key).", uid)
            except Exception as e:
                log.error("Failed to start userbot for %s: %s",
                          uid, type(e).__name__)

    async def start_client(self, user_id: int) -> TelegramClient:
        if user_id in self.clients and self.clients[user_id].is_connected():
            return self.clients[user_id]
        enc = await self.db.get_session_enc(user_id)
        if not enc:
            raise RuntimeError("no session")
        raw = CFG.fernet.decrypt(enc.encode()).decode()
        client = TelegramClient(
            StringSession(raw), CFG.API_ID, CFG.API_HASH,
            device_model="AIConvRooms", system_version="1.0",
            auto_reconnect=True,
        )
        await client.connect()
        if not await client.is_user_authorized():
            raise AuthKeyUnregisteredError(None)
        attach_ingest_handler(client, self)
        self.clients[user_id] = client
        log.info("Userbot started for user %s", user_id)
        return client

    async def stop_all(self) -> None:
        for uid, client in list(self.clients.items()):
            with contextlib.suppress(Exception):
                await client.disconnect()
            self.clients.pop(uid, None)

    async def disconnect_user(self, user_id: int) -> None:
        client = self.clients.pop(user_id, None)
        if client:
            with contextlib.suppress(Exception):
                await client.disconnect()

    async def send_as_user(self, user_id: int, group_id: int, text: str,
                           reply_to: Optional[int] = None) -> int:
        """Send a message through the participant's authorized account.
        If reply_to is provided, sends as a reply (quote) to that msg id."""
        client = self.clients.get(user_id) or await self.start_client(user_id)
        kwargs = {"reply_to": reply_to} if reply_to else {}
        try:
            msg = await client.send_message(int(group_id), text, **kwargs)
            return msg.id
        except FloodWaitError as e:
            log.warning("FloodWait %ss sending as %s; sleeping",
                        e.seconds, user_id)
            await asyncio.sleep(e.seconds + 1)
            msg = await client.send_message(int(group_id), text, **kwargs)
            return msg.id
