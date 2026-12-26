"""
bot/handlers.py — All bot handlers: callbacks, /start, invite flow.

Button-only flow:
  - Sirf /start command hai (private chat me).
  - /link, /disconnect, /setgroup — sab hata diye. Buttons se hoga.
  - Group config button se — bot group me add nahi karna.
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

from bot import texts
from bot.keyboards import K
from config import CFG
from database.mongo import Database
from rooms.registry import ROOM_TYPES, get_room_type
from utils.ids import gen_invite_code, gen_room_id

log = logging.getLogger("rooms.handlers")


class Handlers:
    def __init__(self, db: Database, ai, conv, bots):
        self.db = db
        self.ai = ai
        self.conv = conv
        self.bots = bots
        self.bot: Optional[Client] = None
        self.pending_group: dict[int, str] = {}  # creator_id -> room_id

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

    async def refresh_room_panel(self, room_id: str, chat_id: int) -> None:
        room = await self.db.get_room(room_id)
        if not room:
            return
        settings = await self.db.get_settings(room_id)
        usernames = await self.resolve_usernames(
            [room["creator_id"], room.get("partner_id")])
        is_creator = (room["creator_id"] == chat_id)
        rtype = get_room_type(room.get("room_type", "logical"))

        if room["status"] in ("ready", "active", "paused"):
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

    # ---- account link / disconnect (button-driven) -------------------------
    async def _show_link_help(self, client: Client, chat_id: int) -> None:
        await self.bot.send_message(
            chat_id, texts._LINK_HELP(), reply_markup=K.close_only(),
            parse_mode=enums.ParseMode.MARKDOWN)

    async def _do_disconnect(self, client: Client, uid: int, chat_id: int) -> None:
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
                f"🔌 A participant disconnected their account in "
                f"`{room['room_id']}`.")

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

        await self.db.consume_invite(code, message.from_user.id)
        await self.db.upsert_user(message.from_user.id,
                                  message.from_user.username)
        await self.db.update_room(inv["room_id"],
                                  partner_id=message.from_user.id,
                                  status="linking")

        creator_sess = await self.db.get_session_enc(room["creator_id"])
        creator_msg = ("✅ Creator's account is connected."
                       if creator_sess else
                       "⚠️ Creator's account is NOT connected yet.")
        await message.reply_text(
            f"✅ You joined room `{inv['room_id']}` as **Participant B**.\n\n"
            f"{creator_msg}\n\n"
            "**Next step**: BOTH participants must connect their accounts.\n"
            "Press CONNECT ACCOUNT for instructions.",
            reply_markup=K.linking(inv["room_id"], is_creator=False))
        await self.send_room_event(
            inv["room_id"],
            f"👥 @{message.from_user.username or message.from_user.id} joined "
            f"your room `{inv['room_id']}` as Participant B.")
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
                            f"Use CONNECT ACCOUNT in the room panel.")
            return
        await self.db.update_room(room_id, status="config")
        await self.send_room_event(
            room_id,
            "🔗 Both accounts connected! Creator: configure the target group.")
        await self.refresh_room_panel(room_id, room["creator_id"])

    # ---- group config via userbot (no bot in group) ------------------------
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
            f"🔍 Group `{group_id}` verified. You may now LOCK the room.")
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
            await query.message.edit_text(texts.start_text(),
                                          reply_markup=K.main_menu())
            return
        if data == "help":
            await query.answer()
            await query.message.reply_text(texts.help_text(),
                                           reply_markup=K.close_only())
            return
        if data == "link:how":
            await query.answer()
            await self._show_link_help(client, query.message.chat.id)
            return
        if data == "account:connect":
            await query.answer()
            await self._show_link_help(client, query.message.chat.id)
            return
        if data == "account:disconnect":
            await query.answer()
            await self._do_disconnect(client, uid, query.message.chat.id)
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

    # ---- room routes -------------------------------------------------------
    async def _route_room(self, client: Client, query: CallbackQuery,
                          uid: int, arg: str, room_id: str) -> None:
        await query.answer()

        if arg == "create":
            if room_id not in ROOM_TYPES:
                await query.message.edit_text(
                    "🏠 **CREATE ROOM**\n\nSelect room type:",
                    reply_markup=K.room_type_menu())
                return
            existing = await self.db.get_room_by_creator(uid)
            if existing:
                await query.answer(
                    "⚠️ You already have an active room. Close it first "
                    "from MY ROOMS.", show_alert=True)
                return
            new_id = gen_room_id()
            while await self.db.get_room(new_id):
                new_id = gen_room_id()
            cfg = get_room_type(room_id)
            await self.db.create_room(new_id, uid, room_type=room_id)
            if cfg.get("needs_gender"):
                await query.message.edit_text(
                    f"🎭 **SELECT GENDERS FOR `{new_id}`**\n\n"
                    "Participant A (you) aur Participant B (partner) ka gender "
                    "select karo.\nYe flirting personalities decide karega.",
                    reply_markup=K.gender_select(new_id))
            else:
                await self.refresh_room_panel(new_id, query.message.chat.id)
            return

        if arg == "join":
            await query.message.edit_text(texts.join_text(),
                                          reply_markup=K.close_only())
            return

        if arg == "mine":
            rooms = await self.db.user_rooms(uid)
            await query.message.edit_text(
                texts.my_rooms_text(rooms, uid),
                reply_markup=K.close_only())
            return

        if arg == "stats":
            g = await self.db.global_stats()
            rooms = await self.db.user_rooms(uid)
            await query.message.edit_text(
                f"📊 **STATISTICS**\n\n"
                f"Total rooms: {g['rooms']}\n"
                f"Your rooms: {len(rooms)}\n"
                f"Messages exchanged: {g['messages']}",
                reply_markup=K.main_menu())
            return

        if arg == "statsroom":
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            st = await self.db.room_stats(room_id)
            dur = ""
            if room.get("started_at"):
                start = dt.datetime.fromisoformat(room["started_at"])
                end = (dt.datetime.fromisoformat(room["stopped_at"])
                       if room.get("stopped_at") else dt.datetime.utcnow())
                dur = (f"\nSession duration: "
                       f"{int((end - start).total_seconds() // 60)} min")
            await query.message.reply_text(
                f"📊 **Room {room_id}**\n\nMessages: {st['messages']}\n"
                f"Participant A: {st['a']}\nParticipant B: {st['b']}{dur}",
                reply_markup=K.close_only())
            return

        if arg == "invite":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Only the creator may invite.",
                                   show_alert=True)
                return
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
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        if arg == "members":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Creator only.", show_alert=True)
                return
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
            with contextlib.suppress(Exception):
                await self.conv.stop(room_id)
            await self.db.remove_partner(room_id)
            await query.answer("✅ Partner removed.")
            await self.refresh_room_panel(room_id, query.message.chat.id)
            if room.get("partner_id"):
                with contextlib.suppress(Exception):
                    await self.bot.send_message(
                        room["partner_id"],
                        f"🚫 You have been removed from room `{room_id}`.")
            return

        if arg == "close":
            room = await self.db.get_room(room_id)
            if not room or room["creator_id"] != uid:
                await query.answer("⛔ Creator only.", show_alert=True)
                return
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
            with contextlib.suppress(Exception):
                await self.conv.stop(room_id)
            partner_id = room.get("partner_id")
            await self.db.close_room(room_id)
            await query.answer("🗑️ Room closed.")
            await query.message.edit_text("🗑️ Room closed.",
                                          reply_markup=K.main_menu())
            if partner_id:
                with contextlib.suppress(Exception):
                    await self.bot.send_message(
                        partner_id,
                        f"🗑️ Room `{room_id}` was closed by the creator.")
            return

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
                "Group link, @username, ya chat ID bhejo:\n"
                "• `https://t.me/mygroup`\n"
                "• `@mygroup`\n"
                "• `-1001234567890`\n\n"
                "Bot ko group me add karne ki zaroorat nahi — "
                "participant ke account se verify hoga.",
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

    # ---- control routes (creator OR partner) -------------------------------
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

    # ---- gender routes -----------------------------------------------------
    async def _route_gender(self, query: CallbackQuery, uid: int,
                            arg: str, arg2: str) -> None:
        await query.answer()
        parts = (query.data or "").split(":")

        if arg == "menu":
            room_id = arg2
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await query.message.edit_text(
                f"🎭 **CHANGE GENDERS — `{room_id}`**\n\n"
                f"A = {(room.get('gender_a') or '?').title()}, "
                f"B = {(room.get('gender_b') or '?').title()}",
                reply_markup=K.gender_select(room_id))
            return

        if arg == "done":
            room_id = arg2
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            await self.refresh_room_panel(room_id, query.message.chat.id)
            return

        if arg in ("a", "b") and len(parts) >= 4:
            room_id, gender = parts[2], parts[3]
            room = await self.is_room_participant(uid, room_id)
            if not room:
                await query.answer("⛔ Not your room.", show_alert=True)
                return
            if arg == "a":
                await self.db.update_room(room_id, gender_a=gender)
            else:
                await self.db.update_room(room_id, gender_b=gender)
            room = await self.db.get_room(room_id)
            await query.message.edit_text(
                f"✅ Set — A: {(room.get('gender_a') or '?').title()}, "
                f"B: {(room.get('gender_b') or '?').title()}",
                reply_markup=K.gender_select(room_id))
            return

    # ---- settings ----------------------------------------------------------
    async def _route_settings_view(self, query: CallbackQuery, uid: int,
                                   arg: str) -> None:
        await query.answer()
        if arg == "global":
            await query.message.edit_text(
                "⚙️ **SETTINGS**\n\nPer-room settings are managed inside each "
                "room. Open MY ROOMS → select a room → SETTINGS.",
                reply_markup=K.main_menu())
            return
        room = await self.is_room_participant(uid, arg)
        if not room:
            await query.answer("⛔ Not your room.", show_alert=True)
            return
        s = await self.db.get_settings(arg)
        await query.message.edit_text(
            f"⚙️ **ROOM SETTINGS — {arg}**\n\n"
            f"Topic: {s.get('topic', '—')}\n"
            f"Interval: {s.get('interval', '-')}s · "
            f"Max msgs: {s.get('max_messages', '-')}\n"
            f"Session: {s.get('session_minutes', '-')}min · "
            f"History: {s.get('history_len', '-')}\n"
            f"Daily limit: {s.get('daily_limit', '-')}",
            reply_markup=K.settings_menu(arg))
        return

    CYCLES = {
        "interval": ("interval", [30, 45, 60, 90, 120, 180]),
        "maxmsg": ("max_messages", [20, 40, 60, 80, 120]),
        "minutes": ("session_minutes", [30, 45, 60, 90, 120]),
        "histlen": ("history_len", [10, 20, 30, 50]),
        "daily": ("daily_limit", [60, 120, 200, 400]),
    }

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

        if key == "topic":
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

    # ---- incoming text (invite code + group input) -------------------------
    async def on_text(self, client: Client, message: Message) -> None:
        if not message.text or message.chat.type != enums.ChatType.PRIVATE:
            return
        uid = message.from_user.id
        text = message.text.strip()

        # pending group config?
        room_id = self.pending_group.get(uid)
        if room_id:
            await self._handle_group_input(client, message, uid, room_id, text)
            return

        # invite code?
        code = text.upper()
        if re.fullmatch(r"[A-Z2-9]{8}", code):
            await self._accept_invite(client, message, code)

    # ---- /link /disconnect removed — now button-driven ---------------------
    # (cmd_link and cmd_disconnect are no longer needed; buttons call
    #  _show_link_help and _do_disconnect directly)
