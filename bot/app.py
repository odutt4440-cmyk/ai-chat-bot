"""
bot/app.py — Application bootstrap: bot wiring, startup, shutdown.

Button-only flow:
  - Sirf /start command hai (private chat me).
  - /link, /disconnect, /setgroup — sab hata diye.
  - Private text input: invite code ya group config input ke liye.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
from typing import Optional

from pyrogram import Client, filters

from ai.engine import AIEngine
from bot.handlers import Handlers
from config import CFG
from database.mongo import Database
from rooms.manager import ConversationManager
from userbot.manager import UserbotManager

log = logging.getLogger("rooms.app")


class App:
    def __init__(self):
        self.db = Database(CFG.MONGO_URL, CFG.DB_NAME)
        self.ai = AIEngine()
        self.bots: Optional[UserbotManager] = None
        self.conv: Optional[ConversationManager] = None
        self.handlers: Optional[Handlers] = None
        self.bot: Optional[Client] = None

    async def run(self) -> None:
        await self.db.connect()
        await self.ai.start()

        self.bots = UserbotManager(self.db)
        self.handlers = Handlers(self.db, self.ai, None, self.bots)
        self.conv = ConversationManager(
            self.db, self.ai, self.bots, self.handlers)
        self.handlers.conv = self.conv

        self.bot = Client(
            "ai_rooms_bot",
            api_id=CFG.API_ID or None,
            api_hash=CFG.API_HASH or None,
            bot_token=CFG.BOT_TOKEN,
            in_memory=True,
        )
        h = self.handlers

        @self.bot.on_message(filters.command("start") & filters.private)
        async def _start(c, m):
            await h.cmd_start(c, m)

        @self.bot.on_callback_query()
        async def _cb(c, q):
            await h.on_callback(c, q)

        @self.bot.on_message(
            filters.private & filters.text & ~filters.command(["start"]))
        async def _txt(c, m):
            await h.on_text(c, m)

        stop_evt = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop_evt.set)

        await self.bot.start()
        me = await self.bot.get_me()
        log.info("Bot started as @%s", me.username)

        # IMPORTANT: handlers.bot set karo taaki startup pe
        # send_room_event() kaam kare (NoneType error fix).
        self.handlers.bot = self.bot

        await self.bots.start_all()

        # Resume rooms that were active before shutdown as paused
        for room in await self.db.all_active_rooms():
            if room["status"] == "active":
                await self.db.update_room(room["room_id"], status="paused")
                await self.handlers.send_room_event(
                    room["room_id"],
                    "⚠️ Application restarted — conversation paused. "
                    "Press RESUME (or START) to continue.")

        idle_task = asyncio.create_task(self._idle())
        try:
            await stop_evt.wait()
        finally:
            log.info("Shutting down…")
            for room_id in list(self.conv.running):
                await self.conv.pause(room_id)
            await self.bots.stop_all()
            idle_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await idle_task
            await self.bot.stop()
            await self.ai.close()
            await self.db.close()

    async def _idle(self) -> None:
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.Event().wait()
