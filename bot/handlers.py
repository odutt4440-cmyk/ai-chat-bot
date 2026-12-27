"""
bot/handlers.py — All bot handlers: callbacks, /start, invite flow.

Button-only flow:
  - Sirf /start command hai.
  - Account linking bot ke andar (DM me OTP/2FA).
  - Room creation ke baad Language select (English / Hinglish / Mixed).
  - Settings: Speed (fast/normal/slow) + Reply Quote (ON/OFF).
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import re
from typing import Optional

from pyrogram import Client, enums
from pyrogram import errors as pyro_errors
from pyrogram.types import CallbackQuery, Message
from telethon import TelegramClient
from telethon.errors import (
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
)
from telethon.sessions import StringSession

from bot import texts
from bot.keyboards import K
from config import CFG
from database.mongo import Database
from rooms.registry import (
    ROOM_TYPES,
    get_language,
    get_room_type,
    next_language,
)
from utils.ids import gen_invite_code, gen_room_id

log = logging.getLogger("rooms.handlers")


class Handlers:
    def __init__(self, db: Database, ai, conv, bots):
        self.db = db
        self.ai = ai
        self.conv = conv
        self.bots = bots
        self.bot: Optional[Client] = None
        self.pending_group: dict[int, str] = {}
        self.link_state: dict[int, dict] = {}

    # ---- utility -----------------------------------------------------------
    async def resolve_usernames(self, ids: list) -> dict[int, str]:
        out: dict[int, str] = {}
        for uid in filter(None, ids):
            try:
                u = await self.bot.get_users(uid)
                out[uid] = u.username or str(uid)
            except pyro_errors.RPCError:
                out[uid] = str(uid)
        return out

    async def send_room_event(self, room_id: str, text: str) -> None:
        room = await self.db.get_room(room_id)
        if not room:
            return
        for uid in filter(None, {room["creator_id"], room.get("partner_id")}):
            with contextlib.suppress(pyro_errors.RPCError,
                                     pyro_errors.FloodWait):
                await self.bot.send_message(uid, f"📢 {text}")

    async def is_room_participant(self, user_id: int,
                                  room_id: str) -> Optional[dict]:
        room = await self.db.get_room(room_id)
        if room and user_id in (room["creator_id"], room.get("partner_id") or 0):
            return room
        return None

    async def _safe_edit(self, message: Message, text: str,
                         reply_markup=None) -> None:
        try:
            await message.edit_text(text, reply_markup=reply_markup,
                                    parse_mode=enums.ParseMode.MARKDOWN)
        except pyro_errors.MessageNotModified:
            pass

    async def refresh_room_panel(self, room_id: str, chat_id: int) -> None:
        room = await self.db.get_room(room_id)
        if not room:
            return
        settings = await self.db.get_settings(room_id)
        usernames = await self.resolve_usernames(
            [room["creator_id"], room.get("partner_id")])
        is_creator = (room["creator_id"] == chat_id)
        rtype = get_room_type(room.get("room_type", "logical"))

        if room["status"] in ("ready", "active", "paused", "stopped"):
            txt = texts.control_panel_text(room, settings, usernames)
            if rtype.get("needs_gender"):
                kb = K.flirting_panel(
                    room_id, room["status"] == "active",
                    room["status"] == "paused", is_creator)
            else:
                kb = K.logical_panel(
                    room_id, room["status"] == "active",
                    room["status"] == "paused", is_creator)
            await self.bot.send_message(chat_id, txt, reply_markup=kb)
            if is_creator:
                await self.bot.send_message(
                    chat_id, "👑 Creator controls:",
                    reply_markup=K.creator_panel(room_id))
        else:
            txt = texts.room_status_text(room, settings, usernames)
            if room["status"] == "waiting":
                kb = K.room_waiting(room_id, is_creator)
            elif room["status"] == "linking":
                kb = K.linking(room_id, is_creator)
            elif room["status"] == "config":
                kb = K.group_config(room_id) if is_creator else K.close_only()
            else:
                kb = K.close_only()
            await self.bot.send_message(chat_id, txt, reply_markup=kb)

    # ---- /start ------------------------------------------------------------
    async def cmd_start(self, client: Client, message: Message) -> None:
        self.bot = client
        payload = (message.command[1] if len(message.command) > 1 else "").strip()
        await self.db.upsert_user(message.from_user.id, message.from_user.username)
        if payload.startswith("join_"):
            await self._accept_invite(client, message, payload[5:])
            return
        await message.reply_text(texts.start_text(),
                                 reply_markup=K.main_menu())

    # ---- account link flow -------------------------------------------------
    async def _start_link_flow(self, client: Client, uid: int, chat_id: int) -> None:
        self.bot = client
        self.link_state[uid] = {"stage": "phone"}
        await self.bot.send_message(
            chat_id,
            "🔗 **CONNECT ACCOUNT**\n\n"
            "Send your phone number in international format (e.g. `+919876543210`).\n\n"
            "_Your OTP and 2FA password are only used to create a session — "
            "never stored in plaintext._",
            reply_markup=K.cancel_only(uid))

    async def _handle_link_input(self, client: Client, message: Message,
                                 uid: int, text: str) -> None:
        state = self.link_state.get(uid)
        if not state:
            return
        stage = state.get("stage")
        chat_id = message.chat.id

        if stage == "phone":
            phone = text.strip().replace(" ", "")
            if not re.fullmatch(r"\+?\d{7,15}", phone):
                await message.reply_text(
                    "❌ Invalid phone number. Send in international format "
                    "like `+919876543210`.",
                    reply_markup=K.cancel_only(uid))
                return
            tclient = TelegramClient(StringSession(), CFG.API_ID, CFG.API_HASH)
            await tclient.connect()
            try:
                sent = await tclient.send_code_request(phone)
            except Exception as e:
                await tclient.disconnect()
                self.link_state.pop(uid, None)
                await message.reply_text(
                    f"❌ Could not send code: {type(e).__name__}.",
                    reply_markup=K.main_menu())
                return
            state.update({"stage": "code", "phone": phone,
                          "client": tclient, "hash": sent.phone_code_hash})
            await message.reply_text(
                "📩 OTP sent. Send the login code now.",
                reply_markup=K.cancel_only(uid))
            return

        if stage == "code":
            code = text.strip()
            tclient: TelegramClient = state["client"]
            phone = state["phone"]
            code_hash = state["hash"]
            try:
                await tclient.sign_in(phone, code, phone_code_hash=code_hash)
            except SessionPasswordNeededError:
                state["stage"] = "password"
                await message.reply_text(
                    "🔐 Two-step verification is enabled. Send your 2FA password.")
                return
            except (PhoneCodeInvalidError, PhoneCodeExpiredError):
                await message.reply_text(
                    "❌ Invalid or expired code. Send the code again.",
                    reply_markup=K.cancel_only(uid))
                return
            except Exception as e:
                await message.reply_text(
                    f"❌ Sign-in failed: {type(e).__name__}.",
                    reply_markup=K.cancel_only(uid))
                return
            await self._finalize_link(uid, chat_id, tclient)
            return

        if stage == "password":
            pwd = text.strip()
            tclient: TelegramClient = state["client"]
            try:
                await tclient.sign_in(password=pwd)
            except Exception as e:
                await message.reply_text(
                    f"❌ Wrong password ({type(e).__name__}). Try again.",
                    reply_markup=K.cancel_only(uid))
                return
            await self._finalize_link(uid, chat_id, tclient)
            return

    async def _finalize_link(self, uid: int, chat_id: int,
                             tclient: TelegramClient) -> None:
        try:
            session_str = tclient.session.save()
            encrypted = CFG.fernet.encrypt(session_str.encode()).decode()
            await self.db.save_session(uid, encrypted)
            me = await tclient.get_me()
            await self.db.upsert_user(uid, me.username)
            self.link_state.pop(uid, None)
            await tclient.disconnect()
            await self.bot.send_message(
                chat_id,
                f"✅ Account connected as @{me.username or me.id}.\n\n"
                "You can now use this account in rooms.",
                reply_markup=K.main_menu())
            room = await self.db.get_room_of_participant(uid)
            if room and room["status"] == "linking":
                await self._maybe_ready_for_config(room["room_id"])
        except Exception as e:
            with contextlib.suppress(Exception):
                await tclient.disconnect()
            self.link_state.pop(uid, None)
            await self.bot.send_message(
                chat_id,
                f"❌ Could not save session: {type(e).__name__}.",
                reply_markup=K.main_menu())

    async def _cancel_link_flow(self, uid: int, chat_id: int) -> None:
        state = self.link_state.pop(uid, None)
        if state and state.get("client"):
            with contextlib.suppress(Exception):
                await state["client"].disconnect()
        await self.bot.send_message(
            chat_id, "❌ Account linking cancelled.",
            reply_markup=K.main_menu())

    async def _do_disconnect(self, client: Client, uid: int, chat_id: int) -> None:
        state = self.link_state.pop(uid, None)
        if state and state.get("client"):
            with contextlib.suppress(Exception):
                await state["client"].disconnect()
        await self.db.delete_session(uid)
        await self.bots.disconnect_user(uid)
        await self.bot.send_message(
            chat_id,
            "🔌 Your account session was removed. You can re-link anytime "
            "from the main menu → CONNECT ACCOUNT.",
            reply_markup=K.main_menu())
        room = await self.db.get_room_of_participant(uid)
        if room:
            await self.send_room_event(
                room["room_id"],
                "🔌 A participant disconnected their account.")

    # ---- invite accept -----------------------------------------------------
    async def _accept_invite(self, client: Client, message: Message,
                             code: str) -> None:
        inv = await self.db.get_valid_invite(code)
        if not inv:
            await message.reply_text("❌ Invalid or expired invitation code.",
                                     reply_markup=K.close_only())
            return
        room = await self.db.get_room(inv["room_id"])
        if not room or room["status"] != "waiting":
            await message.reply_text(
                "❌ This room is no longer accepting a partner.",
                reply_markup=K.close_only())
            return
        if message.from_user.id == room["creator_id"]:
            await message.reply_text(
                "❌ You cannot join your own room as a partner.",
                reply_markup=K.close_only())
            return
        if room.get("partner_id"):
            await message.reply_text(
                "❌ This room already has two participants.",
                reply_markup=K.close_only())
            return

        uid = message.from_user.id
        await self.db.consume_invite(code, uid)
        await self.db.upsert_user(uid, message.from_user.username)
        await self.db.update_room(inv["room_id"], partner_id=uid,
                                  status="linking")

        partner_sess = await self.db.get_session_enc(uid)
        if not partner_sess:
            await message.reply_text(
                "✅ You joined the room as **Participant B**.\n\n"
                "⚠️ Your account is NOT connected yet. Connect it now to "
                "continue — press CONNECT ACCOUNT below.",
                reply_markup=K.linking_connect(inv["room_id"]))
        else:
            await message.reply_text(
                "✅ You joined the room as **Participant B**.\n\n"
                "✅ Your account is connected.",
                reply_markup=K.linking(inv["room_id"], is_creator=False))
        await self.send_room_event(
            inv["room_id"],
            f"👥 @{message.from_user.username or uid} joined "
            f"as Participant B.")
        await self._maybe_ready_for_config(inv["room_id"])

    async def _maybe_ready_for_config(self, room_id: str) -> None:
        room = await self.db.get_room(room_id)
        if not room or not room.get("partner_id"):
            return
        a_sess = await self.db.get_session_enc(room["creator_id"])
        b_sess = await self.db.get_session_enc(room["partner_id"])
        if not (a_sess and b_sess):
            for uid, has, who in [
                (room["creator_id"], a_sess, "Creator (A)"),
                (room["partner_id"], b_sess, "Partner (B)"),
            ]:
                if not has:
                    with contextlib.suppress(Exception):
                        await self.bot.send_message(
                            uid,
                            f"⚠️ {who} has not connected their account yet. "
                            f"Use CONNECT ACCOUNT to link now.",
                            reply_markup=K.linking_connect(room_id))
            return
        await self.db.update_room(room_id, status="config")
        await self.send_room_event(
            room_id,
            "🔗 Both accounts connected! Creator: configure the target group.")
        await self.refresh_room_panel(room_id, room["creator_id"])

    # ---- group config via userbot ------------------------------------------
    async def _handle_group_input(self, client: Client, message: Message,
                                  uid: int, room_id: str, raw: str) -> None:
        room = await self.db.get_room(room_id)
        if not room or room["creator_id"] != uid or room["status"] != "config":
            self.pending_group.pop(uid, None)
            return

        try:
            creator_client = await self.bots.start_client(room["creator_id"])
        except Exception:
            await message.reply_text(
                "⚠️ Creator's account not connected. Use CONNECT ACCOUNT first.",
                reply_markup=K.close_only())
            return

        group_id = await self._resolve_group(creator_client, raw)
        if not group_id:
            await message.reply_text(
                f"❌ Could not resolve `{raw}`.\n\n"
                "Make sure the creator's account is a member of that group, "
                "and try again with the link, @username, or chat ID.",
                reply_markup=K.group_config(room_id))
            return

        if not await self._verify_send(creator_client, group_id):
            await message.reply_text(
                "❌ Creator's account cannot send messages in that group.\n"
                "Make sure you're a member and not restricted.",
                reply_markup=K.group_config(room_id))
            return

        if room.get("partner_id"):
            try:
                partner_client = await self.bots.start_client(
                    room["partner_id"])
                if not await self._verify_send(partner_client, group_id):
                    await message.reply_text(
                        "⚠️ Creator can send, but partner cannot.\n"
                        "Partner must be a member of that group.",
                        reply_markup=K.group_config(room_id))
                    return
            except Exception:
                await message.reply_text(
                    "⚠️ Partner's account not connected yet. "
                    "Ask partner to CONNECT ACCOUNT first.",
                    reply_markup=K.group_config(room_id))
                return

        await self.db.update_room(room_id, group_id=group_id)
        self.pending_group.pop(uid, None)
        await self.send_room_event(
            room_id,
            "🔍 Target group verified. You may now LOCK the room.")
        await self.refresh_room_panel(room_id, message.chat.id)

    async def _resolve_group(self, client, raw: str) -> Optional[int]:
        raw = raw.strip()
        m = re.match(r"https?://t\.me/(\+?[\w-]+)", raw)
        if m:
            raw = m.group(1)
        if raw.startswith("@"):
            raw = raw[1:]
        if re.fullmatch(r"-?\d+", raw):
            return int(raw)
        try:
            entity = await client.get_entity(raw)
            return entity.id
        except Exception:
            return None

    async def _verify_send(self, client, group_id: int) -> bool:
        try:
            msg = await client.send_message(
                group_id, "✅ Group verified for this AI room.")
            await msg.delete()
            return True
        except Exception:
            return False

    # ---- callback router ---------------------------------------------------
    async def on_callback(self, client: Client, query: CallbackQuery) -> None:
        self.bot = client
        uid = query.from_user.id
        try:
            await self._route(client, query, uid, query.data or "")
        except pyro_errors.FloodWait as e:
            await query.answer(f"⏳ Rate limited. Retry in {e.value}s.",
                               show_alert=True)
        except Exception:
            log.exception("callback error")
            with contextlib.suppress(Exception):
                await query.answer("❌ Unexpected error.", show_alert=True)

    async def _route(self, client: Client, query: CallbackQuery,
                     uid: int, data: str) -> None:
        await self.db.upsert_user(uid, query.from_user.username)
        parts = data.split(":")
        kind = parts[0] if parts else ""
        arg = parts[1] if len(parts) > 1 else ""
        arg2 = parts[2] if len(parts) > 2 else ""

        if data == "home":
            await query.answer()
            await self._safe_edit(query.message, texts.start_text(),
                                  K.main_menu())
            return
        if data == "help":
            await query.answer()
            await query.message.reply_text(texts.help_text(),
                                           reply_markup=K.close_only())
            return
        if data == "link:how" or data == "account:connect":
            await query.answer()
            await self._start_link_flow(client, uid, query.message.chat.id)
            return
        if data == "account:disconnect":
            await query.answer()
            await self._do_disconnect(client, uid, query.message.chat.id)
            return
        if data == "account:cancel":
            await query.answer()
            await self._cancel_link_flow(uid, query.message.chat.id)
            return

        if kind == "room":
            await self._route_room(client, query, uid, arg, arg2)
        elif kind == "grp":
            await self._route_group(client, query, uid, arg, arg2)
        elif kind == "ctl":
            await self._route_control(client, query, uid, arg, arg2)
        elif kind == "set":
            await self._route_settings_view(query, uid, arg)
        elif kind == "setc":
            await self._route_settings_cycle(query, uid, arg, arg2)
        elif kind == "gen":
            await self._route_gender(query, uid, arg, arg2)
        elif kind == "lang":
            await self._route_language(query, uid, arg, arg2)

    # ---- room routes -------------------------------------------------------
    async def _route_room(self, client: Client, query: CallbackQuery,
                          uid: int, arg: str, room_id: str) -> None:
        if arg == "create":
            if room_id not in ROOM_TYPES:
                await query.answer()
                await self._safe_edit(
                    query.message,
                    "🏠 **CREATE ROOM**\n\nSelect room type:",
                    K.room_type_menu())
                return
            existing = await self.db.get_room_of_participant(uid)
            if existing:
                await query.answer(
                    "⚠️ You already have an active room. Close it first "
                    "from MY ROOMS.", show_alert=True)
                return
            await query.answer()
            new_id = gen_room_id()
            while await self.db.get_room(new_id):
                new_id = gen_room_id()
            cfg = get_room_type(room_id)
            default_lang = cfg.get("language", "hinglish")
            await self.db.create_room(new_id, uid, room_type=room_id,
                                      language=default_lang)
            if cfg.get("needs_gender"):
                await self._safe_edit(
                    query.message,
                    "🎭 **SELECT GENDERS**\n\n"
                    "Select gender for Participant A (you) and Participant B "
                    "(partner).\nThis decides the flirting personalities.",
                    K.gender_select(new_id))
            else:
                await self._safe_edit(
                    query.message,
                    "🌐 **SELECT LANGUAGE**\n\n"
                    "Choose the language for this conversation:",
                    K.language_select(new_id))
            return

        if arg == "join":
            await query.answer()
            await self._safe_edit(query.message, texts.join_text(),
                                  K.close_only())
            return

        if arg == "mine":
            await query.answer()
            rooms = await self.db.user_rooms(uid)
            if not rooms:
                await self._safe_edit(
                    query.message,
                    "👤 **MY ROOMS**\n\nYou have no rooms yet.",
                    K.close_only())
                return
            await self._safe_edit(
                query.message, texts.my_rooms_header(),
                K.my_rooms_kb(rooms, uid))
            return

        if arg == "open":
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await query.answer()
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        if arg == "stats":
            await query.answer()
            g = await self.db.global_stats()
            rooms = await self.db.user_rooms(uid)
            await self._safe_edit(
                query.message,
                f"📊 **STATISTICS**\n\n"
                f"Total rooms: {g['rooms']}\n"
                f"Your rooms: {len(rooms)}\n"
                f"Messages exchanged: {g['messages']}",
                K.main_menu())
            return

        if arg == "statsroom":
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await query.answer()
            st = await self.db.room_stats(room_id)
            dur = ""
            if room.get("started_at"):
                start = dt.datetime.fromisoformat(room["started_at"])
                end = (dt.datetime.fromisoformat(room["stopped_at"])
                       if room.get("stopped_at") else dt.datetime.utcnow())
                dur = (f"\nSession duration: "
                       f"{int((end - start).total_seconds() // 60)} min")
            rtype_cfg = get_room_type(room.get("room_type", "logical"))
            lang_cfg = get_language(room.get("language"))
            await query.message.reply_text(
                f"📊 **STATS — {rtype_cfg['label']}**\n\n"
                f"Language: {lang_cfg['label']}\n"
                f"Messages: {st['messages']}\n"
                f"Participant A: {st['a']}\nParticipant B: {st['b']}{dur}",
                reply_markup=K.close_only())
            return

        if arg == "invite":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Only the creator may invite.",
                                   show_alert=True)
                return
            await query.answer()
            code = gen_invite_code()
            await self.db.create_invite(code, room_id, CFG.INVITE_TTL_MINUTES)
            me = await client.get_me()
            link = f"https://t.me/{me.username}?start=join_{code}"
            await query.message.reply_text(
                texts.invite_text(room_id, code, link, CFG.INVITE_TTL_MINUTES),
                reply_markup=K.room_waiting(room_id, is_creator=True),
                parse_mode=enums.ParseMode.MARKDOWN)
            return

        if arg == "refresh":
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await query.answer()
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        if arg == "members":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Creator only.", show_alert=True)
                return
            await query.answer()
            usernames = await self.resolve_usernames(
                [room["creator_id"], room.get("partner_id")])
            await query.message.reply_text(
                texts.members_text(room, usernames),
                reply_markup=K.members_panel(
                    room_id, has_partner=bool(room.get("partner_id"))),
                parse_mode=enums.ParseMode.MARKDOWN)
            return

        if arg == "removepartner":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Creator only.", show_alert=True)
                return
            await query.answer()
            usernames = await self.resolve_usernames(
                [room["creator_id"], room.get("partner_id")])
            await query.message.reply_text(
                texts.confirm_remove_text(room, usernames),
                reply_markup=K.confirm_remove_partner(room_id),
                parse_mode=enums.ParseMode.MARKDOWN)
            return

        if arg == "removepartner_yes":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Creator only.", show_alert=True)
                return
            await query.answer("✅ Partner removed.")
            with contextlib.suppress(Exception):
                await self.conv.stop(room_id)
            partner_id = room.get("partner_id")
            await self.db.remove_partner(room_id)
            await self.refresh_room_panel(room_id, query.message.chat.id)
            if partner_id:
                with contextlib.suppress(Exception):
                    await self.bot.send_message(
                        partner_id,
                        "🚫 You have been removed from the room.")
            return

        if arg == "close":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Creator only.", show_alert=True)
                return
            await query.answer()
            await query.message.reply_text(
                texts.confirm_close_text(room),
                reply_markup=K.confirm_close(room_id),
                parse_mode=enums.ParseMode.MARKDOWN)
            return

        if arg == "close_yes":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Creator only.", show_alert=True)
                return
            await query.answer("🗑️ Room closed.")
            with contextlib.suppress(Exception):
                await self.conv.stop(room_id)
            partner_id = room.get("partner_id")
            await self.db.close_room(room_id)
            rooms = await self.db.user_rooms(uid)
            if not rooms:
                await self._safe_edit(
                    query.message,
                    "🗑️ Room closed. You have no active rooms.",
                    K.close_only())
            else:
                await self._safe_edit(
                    query.message,
                    "🗑️ Room closed.\n\n" + texts.my_rooms_header(),
                    K.my_rooms_kb(rooms, uid))
            if partner_id:
                with contextlib.suppress(Exception):
                    await self.bot.send_message(
                        partner_id,
                        "🗑️ The room was closed by the creator.")
            return

        await query.answer()

    # ---- group routes (creator only) ---------------------------------------
    async def _route_group(self, client: Client, query: CallbackQuery,
                           uid: int, arg: str, room_id: str) -> None:
        room = await self.db.get_room(room_id)
        if not room:
            await query.answer("Room not found.", show_alert=True)
            return
        if room["creator_id"] != uid:
            await query.answer(
                "⛔ Only the creator may configure/lock/unlock.",
                show_alert=True)
            return

        if arg == "how":
            await query.answer()
            self.pending_group[uid] = room_id
            await query.message.reply_text(
                "➕ **ADD GROUP**\n\n"
                "Send the group link, @username, or chat ID:\n"
                "• `https://t.me/mygroup`\n"
                "• `@mygroup`\n"
                "• `-1001234567890`\n\n"
                "The bot does NOT need to be in the group — verification "
                "happens via participant accounts.",
                reply_markup=K.group_config(room_id),
                parse_mode=enums.ParseMode.MARKDOWN)
            return

        if arg == "lock":
            if not room.get("group_id"):
                await query.answer("Configure a group before locking.",
                                   show_alert=True)
                return
            for p in (room["creator_id"], room.get("partner_id")):
                if not await self.db.get_session_enc(p or 0):
                    await query.answer(
                        "Both participants must connect accounts first.",
                        show_alert=True)
                    return
            await self.db.update_room(room_id, locked=1, status="ready")
            await query.answer("🔒 Room locked.")
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        if arg == "unlock":
            if room["status"] == "active":
                await query.answer("Stop the conversation first.",
                                   show_alert=True)
                return
            await self.db.update_room(room_id, locked=0, status="config")
            await query.answer("🔓 Room unlocked.")
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        await query.answer()

    # ---- control routes ----------------------------------------------------
    async def _route_control(self, client: Client, query: CallbackQuery,
                             uid: int, action: str, room_id: str) -> None:
        room = await self.is_room_participant(uid, room_id)
        if not room:
            await query.answer(
                "⛔ Only room participants may control the conversation.",
                show_alert=True)
            return

        if action == "start":
            if room["status"] == "active":
                await query.answer("Already running.", show_alert=True)
                return
            ok, msg = await self.conv.start(room_id)
            await query.answer(msg, show_alert=not ok)
            if ok:
                await self.send_room_event(room_id, f"▶️ {msg}")
                await self.refresh_room_panel(room_id,
                                              query.message.chat.id)
            return

        if action == "pause":
            ok, msg = await self.conv.pause(room_id)
            await query.answer(msg, show_alert=not ok)
            if ok:
                await self.send_room_event(room_id, "⏸️ Conversation paused.")
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        if action == "resume":
            ok, msg = await self.conv.resume(room_id)
            await query.answer(msg, show_alert=not ok)
            if ok:
                await self.send_room_event(room_id,
                                           "▶️ Conversation resumed.")
                await self.refresh_room_panel(room_id,
                                              query.message.chat.id)
            return

        if action == "stop":
            ok, msg = await self.conv.stop(room_id)
            await query.answer(msg, show_alert=not ok)
            if ok:
                await self.send_room_event(
                    room_id,
                    "⏹️ Conversation stopped. START will continue from "
                    "where you left off.")
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        await query.answer()

    # ---- gender routes -----------------------------------------------------
    async def _route_gender(self, query: CallbackQuery, uid: int,
                            arg: str, arg2: str) -> None:
        parts = (query.data or "").split(":")

        if arg == "menu":
            room_id = arg2
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await query.answer()
            await self._safe_edit(
                query.message,
                f"🎭 **CHANGE GENDERS**\n\n"
                f"A = {(room.get('gender_a') or '?').title()}, "
                f"B = {(room.get('gender_b') or '?').title()}",
                K.gender_select(room_id))
            return

        if arg == "done":
            room_id = arg2
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await query.answer()
            await self._safe_edit(
                query.message,
                "🌐 **SELECT LANGUAGE**\n\n"
                "Choose the language for this conversation:",
                K.language_select(room_id))
            return

        if arg in ("a", "b") and len(parts) >= 4:
            room_id, gender = parts[2], parts[3]
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await query.answer()
            if arg == "a":
                await self.db.update_room(room_id, gender_a=gender)
            else:
                await self.db.update_room(room_id, gender_b=gender)
            room = await self.db.get_room(room_id)
            await self._safe_edit(
                query.message,
                f"✅ Set — A: {(room.get('gender_a') or '?').title()}, "
                f"B: {(room.get('gender_b') or '?').title()}",
                K.gender_select(room_id))
            return

        await query.answer()

    # ---- language routes ---------------------------------------------------
    async def _route_language(self, query: CallbackQuery, uid: int,
                              arg: str, arg2: str) -> None:
        await query.answer()
        parts = (query.data or "").split(":")
        if arg == "set" and len(parts) >= 4:
            room_id, lang = parts[2], parts[3]
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await self.db.update_room(room_id, language=lang)
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        if arg == "menu" and arg2:
            room_id = arg2
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await self._safe_edit(
                query.message,
                f"🌐 **CHANGE LANGUAGE**\n\n"
                f"Current: {get_language(room.get('language'))['label']}",
                K.language_select(room_id))
            return

    # ---- settings ----------------------------------------------------------
    async def _route_settings_view(self, query: CallbackQuery, uid: int,
                                   arg: str) -> None:
        if arg == "global":
            await query.answer()
            await self._safe_edit(
                query.message,
                "⚙️ **SETTINGS**\n\nPer-room settings are managed inside each "
                "room. Open MY ROOMS → select a room → SETTINGS.",
                K.main_menu())
            return
        room = await self.is_room_participant(uid, arg)
        if not room:
            await query.answer("⛔ Not your room.", show_alert=True)
            return
        await query.answer()
        s = await self.db.get_settings(arg)
        rtype_cfg = get_room_type(room.get("room_type", "logical"))
        lang_cfg = get_language(room.get("language"))
        speed_label = (s.get("speed") or "fast").upper()
        reply_label = "ON" if s.get("reply_mode", True) else "OFF"
        topic_line = ""
        if not rtype_cfg.get("needs_gender"):
            topic_line = f"Topic: {s.get('topic', '—')}\n"
        await self._safe_edit(
            query.message,
            f"⚙️ **ROOM SETTINGS — {rtype_cfg['label']}**\n\n"
            f"Language: {lang_cfg['label']}\n"
            f"Speed: {speed_label} · Reply Quote: {reply_label}\n"
            f"{topic_line}"
            f"Interval: {s.get('interval', '-')}s · "
            f"Max msgs: {s.get('max_messages', '-')}\n"
            f"Session: {s.get('session_minutes', '-')}min · "
            f"History: {s.get('history_len', '-')}\n"
            f"Daily limit: {s.get('daily_limit', '-')}",
            K.settings_menu(arg))
        return

    CYCLES = {
        "interval": ("interval", [30, 45, 60, 90, 120, 180]),
        "maxmsg": ("max_messages", [20, 40, 60, 80, 120]),
        "minutes": ("session_minutes", [30, 45, 60, 90, 120]),
        "histlen": ("history_len", [10, 20, 30, 50]),
        "daily": ("daily_limit", [60, 120, 200, 400]),
    }
    SPEEDS = ["fast", "normal", "slow"]

    async def _route_settings_cycle(self, query: CallbackQuery, uid: int,
                                    room_id: str, key: str) -> None:
        if room_id == "g":
            await query.answer("Global defaults via env vars.")
            return
        room = await self.is_room_participant(uid, room_id)
        if not room:
            await query.answer("⛔ Not your room.", show_alert=True)
            return
        s = await self.db.get_settings(room_id)
        await query.answer()

        if key == "resethist":
            await self.db.clear_history(room_id)
            await self.db.seen_msgs.delete_many({"room_id": room_id})
            await self._route_settings_view(query, uid, room_id)
            return

        if key == "language":
            cur = room.get("language") or "hinglish"
            nxt = next_language(cur)
            await self.db.update_room(room_id, language=nxt)
            await self._route_settings_view(query, uid, room_id)
            return

        if key == "speed":
            cur = (s.get("speed") or "fast").lower()
            nxt = (self.SPEEDS[(self.SPEEDS.index(cur) + 1) % len(self.SPEEDS)]
                   if cur in self.SPEEDS else self.SPEEDS[0])
            await self.db.update_settings(room_id, speed=nxt)
            await self._route_settings_view(query, uid, room_id)
            return

        if key == "replymode":
            cur = bool(s.get("reply_mode", True))
            await self.db.update_settings(room_id, reply_mode=not cur)
            await self._route_settings_view(query, uid, room_id)
            return

        if key == "topic":
            rtype_cfg = get_room_type(room.get("room_type", "logical"))
            if rtype_cfg.get("needs_gender"):
                await self._route_settings_view(query, uid, room_id)
                return
            topics = [
                "the future of technology and society",
                "space exploration and humanity",
                "modern education and AI",
                "remote work culture",
                "personal productivity and habits",
                "artificial intelligence and creativity",
                "social media and mental health",
            ]
            cur = s.get("topic", "")
            nxt = (topics[(topics.index(cur) + 1) % len(topics)]
                   if cur in topics else topics[0])
            await self.db.update_settings(room_id, topic=nxt)
            await self._route_settings_view(query, uid, room_id)
            return

        field, values = self.CYCLES[key]
        cur = s.get(field)
        nxt = (values[(values.index(cur) + 1) % len(values)]
               if cur in values else values[0])
        await self.db.update_settings(room_id, **{field: nxt})
        await self._route_settings_view(query, uid, room_id)

    # ---- incoming text -----------------------------------------------------
    async def on_text(self, client: Client, message: Message) -> None:
        if not message.text or message.chat.type != enums.ChatType.PRIVATE:
            return
        uid = message.from_user.id
        text = message.text.strip()

        if uid in self.link_state:
            await self._handle_link_input(client, message, uid, text)
            return

        room_id = self.pending_group.get(uid)
        if room_id:
            await self._handle_group_input(client, message, uid, room_id, text)
            return

        code = text.upper()
        if re.fullmatch(r"[A-Z2-9]{8}", code):
            await self._accept_invite(client, message, code)
