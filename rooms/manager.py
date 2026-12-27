"""
rooms/manager.py — ConversationManager: START/PAUSE/RESUME/STOP + AI loop.

Updates:
  - Speed button priority (fast=5s, normal=12s, slow=25s).
  - ZERO emojis (strict).
  - Proper Quote/Reply (reply_to=last tg_msg_id) — AI text me quote NAHI karega.
  - Strong spelling/grammar rule (zero typos).
  - AI 429 retry with longer backoff.
  - @tag ONLY first message; replies without tag.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import time
from typing import Optional

from telethon.errors import AuthKeyUnregisteredError, FloodWaitError

from ai.engine import AIEngine
from ai.language import language_ok, similar
from ai.personalities import rule_for
from config import CFG
from database.mongo import Database
from rooms.registry import get_language, get_room_type, persona_for
from rooms.tasks import RunningTask

log = logging.getLogger("rooms.conv")


class ConversationManager:
    def __init__(self, db: Database, ai: AIEngine, bots, notify):
        self.db = db
        self.ai = ai
        self.bots = bots
        self.notify = notify
        self.running: dict[str, RunningTask] = {}

    # ---- control -----------------------------------------------------------
    async def start(self, room_id: str) -> tuple[bool, str]:
        if room_id in self.running and not self.running[room_id].task.done():
            return False, "A conversation task is already running for this room."
        room = await self.db.get_room(room_id)
        if not room or not room["group_id"] or not room["locked"]:
            return False, "Room is not locked/verified. Configure and lock it first."
        for uid in (room["creator_id"], room["partner_id"]):
            enc = await self.db.get_session_enc(uid or 0)
            if not enc:
                return False, "Both participants must connect their accounts first."

        existing = await self.db.count_history(room_id)
        if existing == 0:
            await self.db.seen_msgs.delete_many({"room_id": room_id})
            await self.db.update_room(
                room_id, status="active",
                started_at=dt.datetime.utcnow().isoformat(),
                stopped_at=None, msg_count_a=0, msg_count_b=0)
            resumed = False
        else:
            await self.db.update_room(
                room_id, status="active",
                started_at=room.get("started_at") or dt.datetime.utcnow().isoformat(),
                stopped_at=None)
            resumed = True

        pause = asyncio.Event()
        pause.set()
        task = asyncio.create_task(self._run(room_id))
        self.running[room_id] = RunningTask(task=task, pause_event=pause)
        return True, ("Continuing the conversation from where it stopped."
                      if resumed else "Conversation started.")

    async def pause(self, room_id: str) -> tuple[bool, str]:
        rt = self.running.get(room_id)
        room = await self.db.get_room(room_id)
        if room and room["status"] == "active":
            await self.db.update_room(room_id, status="paused")
        if not rt or rt.task.done():
            return False, "No active conversation task for this room."
        rt.pause_event.clear()
        return True, "Conversation paused. History preserved."

    async def resume(self, room_id: str) -> tuple[bool, str]:
        rt = self.running.get(room_id)
        if not rt or rt.task.done():
            return False, "No pausable conversation task for this room."
        room = await self.db.get_room(room_id)
        if not room or room["status"] != "paused":
            return False, "Room is not paused."
        await self.db.update_room(room_id, status="active")
        rt.pause_event.set()
        return True, "Conversation resumed."

    async def stop(self, room_id: str) -> tuple[bool, str]:
        rt = self.running.get(room_id)
        if rt:
            rt.stop_flag = True
            rt.pause_event.set()
            rt.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await rt.task
            self.running.pop(room_id, None)
        await self.db.update_room(
            room_id, status="stopped",
            stopped_at=dt.datetime.utcnow().isoformat())
        return True, ("Conversation stopped. History preserved — "
                      "START will continue from where you left off.")

    # ---- helpers -----------------------------------------------------------
    def _safe_tag(self, uid: int, username: str) -> str:
        if username and not str(username).isdigit():
            return f"@{username}"
        return ""

    def _interval_seconds(self, settings: dict) -> int:
        """Speed setting takes priority over raw interval."""
        speed = (settings.get("speed") or "fast").lower()
        speed_map = {"fast": 5, "normal": 12, "slow": 25}
        if speed in speed_map:
            return speed_map[speed]
        try:
            iv = int(settings.get("interval") or 0)
        except Exception:
            iv = 0
        return iv if iv > 0 else 8

    # ---- AI loop -----------------------------------------------------------
    async def _run(self, room_id: str) -> None:
        rt = self.running[room_id]
        room = await self.db.get_room(room_id)
        settings = await self.db.get_settings(room_id)
        usernames = await self.notify.resolve_usernames(
            [room["creator_id"], room["partner_id"]])
        username_a = usernames.get(room["creator_id"], str(room["creator_id"]))
        username_b = usernames.get(room["partner_id"], str(room["partner_id"]))
        tag_a = self._safe_tag(room["creator_id"], username_a)
        tag_b = self._safe_tag(room["partner_id"], username_b)

        deadline = time.time() + settings["session_minutes"] * 60
        sent_this_session = 0
        recent_outputs: list[str] = []

        while sent_this_session < settings["max_messages"] and time.time() < deadline:
            await rt.pause_event.wait()
            if rt.stop_flag or room_id not in self.running:
                return
            room = await self.db.get_room(room_id)
            if not room or room["status"] not in ("active", "paused"):
                return

            history = await self.db.get_history(room_id, settings["history_len"])
            if not history:
                role = "A"
            else:
                last_role = "A"
                for h in reversed(history):
                    if h["role"] in ("A", "B"):
                        last_role = h["role"]
                        break
                role = "B" if last_role == "A" else "A"

            sender_id = room["creator_id"] if role == "A" else room["partner_id"]
            if not sender_id:
                return
            if await self.db.usage_today(sender_id) >= settings["daily_limit"]:
                await self.notify.send_room_event(
                    room_id, "🚦 Daily message limit reached. Conversation paused.")
                await self.pause(room_id)
                return

            room_type_key = room.get("room_type", "flirting")
            room_type = get_room_type(room_type_key)

            lang_key = room.get("language") or room_type.get("language", "hinglish")
            lang_cfg = get_language(lang_key)
            lang_guard = lang_cfg["guard"]

            gender = (room.get("gender_a" if role == "A" else "gender_b")
                      or ("male" if role == "A" else "female"))
            persona = persona_for(room_type_key, role, gender)

            partner_username = username_b if role == "A" else username_a
            partner_tag = tag_b if role == "A" else tag_a
            partner_gender = (room.get("gender_b") if role == "A"
                              else room.get("gender_a")) or "female"

            # ---- strict style + spelling + NO double-quote + NO emoji ------
            short_style = (
                "\nSTYLE: Keep it SHORT — max 1-2 lines (<= 160 chars). "
                "STRICT: ZERO emojis. No emoji at all. Plain text only. "
                "Sound like a real human, not an AI. "
                "Zero spelling mistakes, proper grammar, no broken words, "
                "no random gibberish. Write clean Roman script only. "
                "CRITICAL: Write ONLY your own fresh reply text. "
                "DO NOT repeat, copy, or quote the other person's message. "
                "DO NOT use '>' quote markers. "
                "Telegram reply/quote is already handled automatically."
            )
            system = persona + short_style + "\n" + rule_for(lang_key)
            if room_type["needs_gender"]:
                system += (f"\nYour partner is {partner_gender} "
                           f"(@{partner_username}).")
            else:
                system += (f"\nTopic: {settings['topic']}\n"
                           f"Partner: @{partner_username}")

            # third-person context inject
            tp = [h for h in history if h["role"] == "system"]
            tp_prefix = ""
            if tp:
                tp_context = "\n".join(m["text"] for m in tp[-3:])
                tp_prefix = (
                    f"[Recent third-person interactions:\n{tp_context}\n]\n"
                    f"NOTE: If an outsider tagged/replied, reply them briefly in a "
                    f"friendly familiar way, then immediately bring focus back to "
                    f"your partner A<->B chat.\n\n"
                )

            is_first = not history
            lang_word = lang_cfg["short"]

            if role == "A":
                if is_first:
                    tag_part = f" Tag them with {partner_tag}." if partner_tag else ""
                    if room_type["needs_gender"]:
                        prompt = (f"Start the flirting chat now.{tag_part} "
                                  f"Short, playful, {lang_word}. NO emojis. "
                                  f"Zero spelling mistakes.")
                    else:
                        prompt = (f"Start a casual logical chat.{tag_part} "
                                  f"Short, casual {lang_word}. NO emojis. "
                                  f"Zero spelling mistakes.")
                else:
                    last_b = next((h["text"] for h in reversed(history)
                                   if h["role"] == "B"), "...")
                    if room_type["needs_gender"]:
                        prompt = (f"They said: \"{last_b}\". "
                                  f"Write ONLY your own fresh reply "
                                  f"(do NOT repeat or quote their words). "
                                  f"Short, flirty {lang_word}. NO emojis. "
                                  f"DO NOT @tag anyone. Zero spelling mistakes.")
                    else:
                        prompt = (f"They said: \"{last_b}\". "
                                  f"Write ONLY your own fresh reply "
                                  f"(do NOT repeat or quote their words). "
                                  f"Short, casual {lang_word}. NO emojis. "
                                  f"DO NOT @tag anyone. Zero spelling mistakes.")
            else:
                if is_first:
                    tag_part = f" Tag them with {partner_tag}." if partner_tag else ""
                    if room_type["needs_gender"]:
                        prompt = (f"Start the flirting chat now.{tag_part} "
                                  f"Short, playful, {lang_word}. NO emojis. "
                                  f"Zero spelling mistakes.")
                    else:
                        prompt = (f"Start a casual logical chat.{tag_part} "
                                  f"Short, casual {lang_word}. NO emojis. "
                                  f"Zero spelling mistakes.")
                else:
                    last_a = next((h["text"] for h in reversed(history)
                                   if h["role"] == "A"), "...")
                    if room_type["needs_gender"]:
                        prompt = (f"They said: \"{last_a}\". "
                                  f"Write ONLY your own fresh reply "
                                  f"(do NOT repeat or quote their words). "
                                  f"Short, flirty {lang_word}. NO emojis. "
                                  f"DO NOT @tag anyone. Zero spelling mistakes.")
                    else:
                        prompt = (f"They said: \"{last_a}\". "
                                  f"Write ONLY your own fresh reply "
                                  f"(do NOT repeat or quote their words). "
                                  f"Short, casual {lang_word}. NO emojis. "
                                  f"DO NOT @tag anyone. Zero spelling mistakes.")

            prompt = tp_prefix + prompt

            try:
                text = await self.ai.chat(system, history, prompt)
            except Exception as e:
                log.error("AI generation failed for room %s: %s",
                          room_id, type(e).__name__)
                await self.notify.send_room_event(
                    room_id, "⚠️ AI provider error — retrying shortly.")
                # Longer wait so rate limit resets (429)
                await asyncio.sleep(30)
                continue

            # strip accidental '>' quote lines
            cleaned_lines = [line for line in text.splitlines()
                             if not line.lstrip().startswith(">")]
            text = "\n".join(cleaned_lines).strip() or text

            # language guard
            if not language_ok(text, lang_guard):
                reminder = ("Respond ONLY in clean English — no Hindi/Hinglish."
                            if lang_guard == "english"
                            else "Respond in Roman-script Hinglish (no Devanagari).")
                with contextlib.suppress(Exception):
                    text = await self.ai.chat(
                        system, history, prompt + f"\nSTRICT REMINDER: {reminder}")
            if not language_ok(text, lang_guard):
                log.warning("Language guard suppressed output in room %s", room_id)
                await asyncio.sleep(5)
                continue

            # anti-repetition
            if any(similar(text, prev) for prev in recent_outputs[-4:]):
                with contextlib.suppress(Exception):
                    text = await self.ai.chat(
                        system, history,
                        prompt + "\nIMPORTANT: avoid repeating earlier phrasing; "
                                 "take a genuinely fresh angle.")
            recent_outputs.append(text)

            # ---- proper quote/reply to last message ------------------------
            reply_to = None
            if settings.get("reply_mode", True):
                reply_to = await self.db.get_last_msg_id(room_id)

            try:
                msg_id = await self.bots.send_as_user(
                    sender_id, room["group_id"], text, reply_to=reply_to)
            except AuthKeyUnregisteredError:
                await self.notify.send_room_event(
                    room_id,
                    "⚠️ A participant's session is no longer authorized. "
                    "Conversation stopped.")
                await self.stop(room_id)
                return
            except FloodWaitError as e:
                await asyncio.sleep(min(e.seconds, 60))
                continue

            await self.db.add_history(room_id, role, text, msg_id)
            await self.db.incr_usage(sender_id)
            if role == "A":
                await self.db.update_room(
                    room_id, msg_count_a=room["msg_count_a"] + 1)
            else:
                await self.db.update_room(
                    room_id, msg_count_b=room["msg_count_b"] + 1)
            sent_this_session += 1
            await asyncio.sleep(self._interval_seconds(settings))
