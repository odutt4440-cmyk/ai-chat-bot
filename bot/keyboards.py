"""
bot/keyboards.py — All inline keyboards (button-only flow).

Style mapping (Kurigram ButtonStyle):
  SUCCESS -> green   (CREATE, START, DONE, INVITE, CONNECT)
  PRIMARY -> blue    (type select, PAUSE, SETTINGS, MY ROOMS, BACK)
  DANGER  -> red     (STOP, CLOSE ROOM, REMOVE PARTNER, DISCONNECT, CANCEL)
  DEFAULT -> gray    (avoided — use PRIMARY)
"""
from __future__ import annotations

from typing import Optional

from pyrogram import enums
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from rooms.registry import ROOM_TYPES, style_for, LANGUAGES


def _style(name: str) -> Optional[object]:
    mapping = {
        "success": "SUCCESS",
        "primary": "PRIMARY",
        "danger": "DANGER",
        "default": "PRIMARY",   # fallback grey nahi, blue
    }
    attr = mapping.get(name)
    return getattr(enums.ButtonStyle, attr, None) if attr else None


class K:
    # ---- main menu ---------------------------------------------------------
    @staticmethod
    def main_menu() -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("🏠 CREATE ROOM", callback_data="room:create",
                                  style=_style("success")),
             InlineKeyboardButton("🤝 JOIN ROOM", callback_data="room:join",
                                  style=_style("primary"))],
            [InlineKeyboardButton("👤 MY ROOMS", callback_data="room:mine",
                                  style=_style("primary")),
             InlineKeyboardButton("📊 STATISTICS", callback_data="room:stats",
                                  style=_style("primary"))],
            [InlineKeyboardButton("🔗 CONNECT ACCOUNT",
                                  callback_data="account:connect",
                                  style=_style("success")),
             InlineKeyboardButton("🔌 DISCONNECT",
                                  callback_data="account:disconnect",
                                  style=_style("danger"))],
            [InlineKeyboardButton("❓ HELP", callback_data="help",
                                  style=_style("primary"))],
        ])

    # ---- MY ROOMS list (buttons per room) ----------------------------------
    @staticmethod
    def my_rooms_kb(rooms: list[dict], uid: int) -> InlineKeyboardMarkup:
        rows = []
        for r in rooms:
            role = "👑" if r["creator_id"] == uid else "👥"
            rtype = "💕" if r.get("room_type") == "flirting" else "🧠"
            status_emoji = {
                "waiting": "⏳", "linking": "🔗", "config": "⚙️",
                "ready": "✅", "active": "▶️", "paused": "⏸️",
                "stopped": "⏹️",
            }.get(r["status"], "•")
            label = f"{rtype} {status_emoji} {r['room_id']} {role}"
            rows.append([InlineKeyboardButton(
                label, callback_data=f"room:open:{r['room_id']}",
                style=_style("primary"))])
        rows.append([InlineKeyboardButton("⬅️ BACK", callback_data="home",
                                          style=_style("primary"))])
        return InlineKeyboardMarkup(rows)

    # ---- room type menu ----------------------------------------------------
    @staticmethod
    def room_type_menu() -> InlineKeyboardMarkup:
        rows = []
        for key, cfg in ROOM_TYPES.items():
            rows.append([InlineKeyboardButton(
                cfg["label"],
                callback_data=f"room:create:{key}",
                style=style_for(key))])
        rows.append([InlineKeyboardButton("⬅️ BACK", callback_data="home",
                                          style=_style("primary"))])
        return InlineKeyboardMarkup(rows)

    # ---- gender select -----------------------------------------------------
    @staticmethod
    def gender_select(room_id: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("👨 Male (A)", callback_data=f"gen:a:{room_id}:male",
                                  style=_style("primary")),
             InlineKeyboardButton("👩 Female (A)", callback_data=f"gen:a:{room_id}:female",
                                  style=_style("primary"))],
            [InlineKeyboardButton("👨 Male (B)", callback_data=f"gen:b:{room_id}:male",
                                  style=_style("primary")),
             InlineKeyboardButton("👩 Female (B)", callback_data=f"gen:b:{room_id}:female",
                                  style=_style("primary"))],
            [InlineKeyboardButton("✅ DONE", callback_data=f"gen:done:{room_id}",
                                  style=_style("success"))],
            [InlineKeyboardButton("⬅️ BACK", callback_data="home",
                                  style=_style("primary"))],
        ])

    # ---- language select ---------------------------------------------------
    @staticmethod
    def language_select(room_id: str) -> InlineKeyboardMarkup:
        rows = []
        for lang_key, cfg in LANGUAGES.items():
            rows.append([InlineKeyboardButton(
                cfg["label"],
                callback_data=f"lang:set:{room_id}:{lang_key}",
                style=_style("primary"))])
        rows.append([InlineKeyboardButton("⬅️ BACK", callback_data="home",
                                          style=_style("primary"))])
        return InlineKeyboardMarkup(rows)

    # ---- waiting panel -----------------------------------------------------
    @staticmethod
    def room_waiting(room_id: str, is_creator: bool) -> InlineKeyboardMarkup:
        rows = []
        if is_creator:
            rows.append([InlineKeyboardButton(
                "📨 INVITE PARTNER", callback_data=f"room:invite:{room_id}",
                style=_style("success"))])
            rows.append([InlineKeyboardButton(
                "⚙️ SETTINGS", callback_data=f"set:room:{room_id}",
                style=_style("primary")),
                InlineKeyboardButton(
                    "🗑️ CLOSE ROOM", callback_data=f"room:close:{room_id}",
                    style=_style("danger"))])
        else:
            rows.append([InlineKeyboardButton(
                "⚙️ SETTINGS", callback_data=f"set:room:{room_id}",
                style=_style("primary"))])
        rows.append([InlineKeyboardButton("⬅️ BACK", callback_data="room:mine",
                                          style=_style("primary"))])
        return InlineKeyboardMarkup(rows)

    # ---- linking panel -----------------------------------------------------
    @staticmethod
    def linking(room_id: str, is_creator: bool) -> InlineKeyboardMarkup:
        rows = [
            [InlineKeyboardButton("🔗 CONNECT ACCOUNT",
                                  callback_data="account:connect",
                                  style=_style("success"))],
            [InlineKeyboardButton("🔄 REFRESH STATUS",
                                  callback_data=f"room:refresh:{room_id}",
                                  style=_style("primary"))],
        ]
        if is_creator:
            rows.append([InlineKeyboardButton(
                "🗑️ CLOSE ROOM", callback_data=f"room:close:{room_id}",
                style=_style("danger"))])
        rows.append([InlineKeyboardButton("⬅️ BACK", callback_data="room:mine",
                                          style=_style("primary"))])
        return InlineKeyboardMarkup(rows)

    # ---- linking connect ---------------------------------------------------
    @staticmethod
    def linking_connect(room_id: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("🔗 CONNECT ACCOUNT",
                                  callback_data="account:connect",
                                  style=_style("success"))],
            [InlineKeyboardButton("🔄 REFRESH STATUS",
                                  callback_data=f"room:refresh:{room_id}",
                                  style=_style("primary"))],
            [InlineKeyboardButton("🗑️ CLOSE ROOM",
                                  callback_data=f"room:close:{room_id}",
                                  style=_style("danger"))],
            [InlineKeyboardButton("⬅️ BACK", callback_data="room:mine",
                                  style=_style("primary"))],
        ])

    # ---- cancel only -------------------------------------------------------
    @staticmethod
    def cancel_only(uid: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ CANCEL",
                                  callback_data="account:cancel",
                                  style=_style("danger"))],
        ])

    # ---- group config panel ------------------------------------------------
    @staticmethod
    def group_config(room_id: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ ADD GROUP", callback_data=f"grp:how:{room_id}",
                                  style=_style("success"))],
            [InlineKeyboardButton("🔒 LOCK ROOM", callback_data=f"grp:lock:{room_id}",
                                  style=_style("primary")),
             InlineKeyboardButton("🗑️ CLOSE ROOM",
                                  callback_data=f"room:close:{room_id}",
                                  style=_style("danger"))],
            [InlineKeyboardButton("⬅️ BACK", callback_data="room:mine",
                                  style=_style("primary"))],
        ])

    # ---- control panel (flirting) ------------------------------------------
    @staticmethod
    def flirting_panel(room_id: str, active: bool, paused: bool,
                       is_creator: bool) -> InlineKeyboardMarkup:
        rows = []
        if paused:
            rows.append([InlineKeyboardButton(
                "▶️ RESUME", callback_data=f"ctl:resume:{room_id}",
                style=_style("success"))])
        else:
            rows.append([InlineKeyboardButton(
                "▶️ START", callback_data=f"ctl:start:{room_id}",
                style=_style("success"))])
            if active:
                rows.append([InlineKeyboardButton(
                    "⏸️ PAUSE", callback_data=f"ctl:pause:{room_id}",
                    style=_style("primary"))])
        rows.append([InlineKeyboardButton(
            "⏹️ STOP", callback_data=f"ctl:stop:{room_id}",
            style=_style("danger"))])
        rows.append([InlineKeyboardButton(
            "🎭 CHANGE GENDER", callback_data=f"gen:menu:{room_id}",
            style=_style("primary")),
            InlineKeyboardButton(
                "🌐 LANGUAGE", callback_data=f"lang:menu:{room_id}",
                style=_style("primary"))])
        rows.append([InlineKeyboardButton(
            "⚡ SPEED", callback_data=f"setc:{room_id}:speed",
            style=_style("primary")),
            InlineKeyboardButton("🔁 Reply Quote", callback_data=f"setc:{room_id}:replymode",
                                 style=_style("primary"))])
        rows.append([InlineKeyboardButton(
            "📊 STATS", callback_data=f"room:statsroom:{room_id}",
            style=_style("primary")),
            InlineKeyboardButton("⚙️ SETTINGS",
                                 callback_data=f"set:room:{room_id}",
                                 style=_style("primary"))])
        if is_creator:
            rows.append([InlineKeyboardButton(
                "👥 MEMBERS", callback_data=f"room:members:{room_id}",
                style=_style("primary")),
                InlineKeyboardButton(
                    "🗑️ CLOSE ROOM", callback_data=f"room:close:{room_id}",
                    style=_style("danger"))])
        rows.append([InlineKeyboardButton("⬅️ BACK", callback_data="room:mine",
                                          style=_style("primary"))])
        return InlineKeyboardMarkup(rows)

    # ---- control panel (logical) -------------------------------------------
    @staticmethod
    def logical_panel(room_id: str, active: bool, paused: bool,
                      is_creator: bool) -> InlineKeyboardMarkup:
        rows = []
        if paused:
            rows.append([InlineKeyboardButton(
                "▶️ RESUME", callback_data=f"ctl:resume:{room_id}",
                style=_style("success"))])
        else:
            rows.append([InlineKeyboardButton(
                "▶️ START", callback_data=f"ctl:start:{room_id}",
                style=_style("success"))])
            if active:
                rows.append([InlineKeyboardButton(
                    "⏸️ PAUSE", callback_data=f"ctl:pause:{room_id}",
                    style=_style("primary"))])
        rows.append([InlineKeyboardButton(
            "⏹️ STOP", callback_data=f"ctl:stop:{room_id}",
            style=_style("danger"))])
        rows.append([InlineKeyboardButton(
            "🌐 LANGUAGE", callback_data=f"lang:menu:{room_id}",
            style=_style("primary"))])
        rows.append([InlineKeyboardButton(
            "⚡ SPEED", callback_data=f"setc:{room_id}:speed",
            style=_style("primary")),
            InlineKeyboardButton("🔁 Reply Quote", callback_data=f"setc:{room_id}:replymode",
                                 style=_style("primary"))])
        rows.append([InlineKeyboardButton(
            "📊 STATS", callback_data=f"room:statsroom:{room_id}",
            style=_style("primary")),
            InlineKeyboardButton("⚙️ SETTINGS",
                                 callback_data=f"set:room:{room_id}",
                                 style=_style("primary"))])
        if is_creator:
            rows.append([InlineKeyboardButton(
                "👥 MEMBERS", callback_data=f"room:members:{room_id}",
                style=_style("primary")),
                InlineKeyboardButton(
                    "🗑️ CLOSE ROOM", callback_data=f"room:close:{room_id}",
                    style=_style("danger"))])
        rows.append([InlineKeyboardButton("⬅️ BACK", callback_data="room:mine",
                                          style=_style("primary"))])
        return InlineKeyboardMarkup(rows)

    # ---- members panel -----------------------------------------------------
    @staticmethod
    def members_panel(room_id: str, has_partner: bool) -> InlineKeyboardMarkup:
        rows = []
        if has_partner:
            rows.append([InlineKeyboardButton(
                "🚫 REMOVE PARTNER",
                callback_data=f"room:removepartner:{room_id}",
                style=_style("danger"))])
        rows.append([InlineKeyboardButton("⬅️ BACK",
                                          callback_data=f"room:refresh:{room_id}",
                                          style=_style("primary"))])
        return InlineKeyboardMarkup(rows)

    # ---- confirm remove partner --------------------------------------------
    @staticmethod
    def confirm_remove_partner(room_id: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton(
                "✅ YES, REMOVE", callback_data=f"room:removepartner_yes:{room_id}",
                style=_style("danger")),
             InlineKeyboardButton("❌ CANCEL",
                                  callback_data=f"room:refresh:{room_id}",
                                  style=_style("primary"))],
        ])

    # ---- confirm close room ------------------------------------------------
    @staticmethod
    def confirm_close(room_id: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton(
                "✅ YES, CLOSE", callback_data=f"room:close_yes:{room_id}",
                style=_style("danger")),
             InlineKeyboardButton("❌ CANCEL",
                                  callback_data=f"room:refresh:{room_id}",
                                  style=_style("primary"))],
        ])

    # ---- creator unlock panel ----------------------------------------------
    @staticmethod
    def creator_panel(room_id: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("🔓 UNLOCK ROOM",
                                  callback_data=f"grp:unlock:{room_id}",
                                  style=_style("danger"))],
            [InlineKeyboardButton("⬅️ BACK", callback_data="room:mine",
                                  style=_style("primary"))],
        ])

    # ---- settings menu -----------------------------------------------------
    @staticmethod
    def settings_menu(room_id: Optional[str]) -> InlineKeyboardMarkup:
        p = f"set:room:{room_id}" if room_id else "set:global"
        prefix = f"setc:{room_id or 'g'}"
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("🌐 Language", callback_data=f"{prefix}:language",
                                  style=_style("primary")),
             InlineKeyboardButton("💬 Topic", callback_data=f"{prefix}:topic",
                                  style=_style("primary"))],
            [InlineKeyboardButton("⚡ Speed", callback_data=f"{prefix}:speed",
                                  style=_style("primary")),
             InlineKeyboardButton("🔁 Reply Quote", callback_data=f"{prefix}:replymode",
                                  style=_style("primary"))],
            [InlineKeyboardButton("✉️ Max messages", callback_data=f"{prefix}:maxmsg",
                                  style=_style("primary")),
             InlineKeyboardButton("⌛ Session length", callback_data=f"{prefix}:minutes",
                                  style=_style("primary"))],
            [InlineKeyboardButton("🧠 History length", callback_data=f"{prefix}:histlen",
                                  style=_style("primary")),
             InlineKeyboardButton("🚦 Daily limit", callback_data=f"{prefix}:daily",
                                  style=_style("primary"))],
            [InlineKeyboardButton("♻️ Reset conversation",
                                  callback_data=f"{prefix}:resethist",
                                  style=_style("danger"))],
            [InlineKeyboardButton("⬅️ BACK", callback_data=p,
                                  style=_style("primary"))],
        ])

    # ---- close only --------------------------------------------------------
    @staticmethod
    def close_only() -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("⬅️ BACK", callback_data="home",
                                   style=_style("primary"))]])
