"""
database/mongo.py — MongoDB (motor) persistence layer.
(Updated: tg_msg_id in history, get_last_msg_id, speed setting, reply_mode)
"""
from __future__ import annotations

import contextlib
import datetime as dt
import logging
from typing import Any, Optional

from motor.motor_asyncio import AsyncIOMotorClient

from config import CFG

log = logging.getLogger("rooms.db")


class Database:
    def __init__(self, url: str, db_name: str):
        self.url = url
        self.db_name = db_name
        self.client: Optional[AsyncIOMotorClient] = None
        self.db = None

    # ---- lifecycle ---------------------------------------------------------
    async def connect(self) -> None:
        self.client = AsyncIOMotorClient(self.url)
        self.db = self.client[self.db_name]
        await self._ensure_indexes()

    async def close(self) -> None:
        if self.client:
            self.client.close()

    async def _ensure_indexes(self) -> None:
        await self.db.history.create_index([("room_id", 1), ("_id", 1)])
        await self.db.rooms.create_index([("creator_id", 1), ("status", 1)])
        await self.db.rooms.create_index([("partner_id", 1)])
        await self.db.seen_msgs.create_index(
            [("room_id", 1), ("tg_msg_id", 1)], unique=True)
        await self.db.usage_daily.create_index(
            [("user_id", 1), ("day", 1)], unique=True)
        await self.db.invites.create_index([("room_id", 1)])
        await self.db.sessions.create_index([("user_id", 1)], unique=True)

    # ---- users -------------------------------------------------------------
    async def upsert_user(self, user_id: int, username: Optional[str]) -> None:
        await self.db.users.update_one(
            {"_id": user_id},
            {"$set": {"username": username or "",
                      "created_at": dt.datetime.utcnow().isoformat()}},
            upsert=True,
        )

    async def get_username(self, user_id: int) -> Optional[str]:
        doc = await self.db.users.find_one({"_id": user_id})
        return doc.get("username") if doc else None

    # ---- rooms -------------------------------------------------------------
    async def create_room(self, room_id: str, creator_id: int,
                          room_type: str = "flirting",
                          language: str = "hinglish") -> None:
        await self.db.rooms.insert_one({
            "_id": room_id,
            "room_id": room_id,
            "creator_id": creator_id,
            "partner_id": None,
            "status": "waiting",
            "room_type": room_type,
            "language": language,          # english | hinglish | mixed
            "gender_a": "male",
            "gender_b": "female",
            "group_id": None,
            "locked": 0,
            "topic": None,
            "created_at": dt.datetime.utcnow().isoformat(),
            "started_at": None,
            "stopped_at": None,
            "msg_count_a": 0,
            "msg_count_b": 0,
        })
        await self.db.settings.update_one(
            {"_id": room_id},
            {"$setOnInsert": {
                "room_id": room_id,
                "topic": "the future of technology and society",
                "interval": 20,                # fast default (seconds)
                "speed": "fast",               # fast | normal | slow
                "reply_mode": True,            # always quote/reply previous msg
                "max_messages": CFG.DEFAULT_MAX_MESSAGES,
                "session_minutes": CFG.DEFAULT_SESSION_MINUTES,
                "max_len": CFG.DEFAULT_MAX_LEN,
                "history_len": CFG.DEFAULT_HISTORY_LEN,
                "mention_policy": "first_only",
                "daily_limit": CFG.DEFAULT_DAILY_LIMIT,
                "personality_a": "",
                "personality_b": "",
            }},
            upsert=True,
        )

    async def get_room(self, room_id: str) -> Optional[dict]:
        doc = await self.db.rooms.find_one({"_id": room_id})
        if doc:
            doc["room_id"] = doc.pop("_id")
        return doc

    async def get_room_by_creator(self, user_id: int) -> Optional[dict]:
        doc = await self.db.rooms.find_one(
            {"creator_id": user_id,
             "status": {"$nin": ["stopped", "cancelled"]}},
            sort=[("created_at", -1)],
        )
        if doc:
            doc["room_id"] = doc.pop("_id")
        return doc

    async def get_room_of_participant(self, user_id: int) -> Optional[dict]:
        doc = await self.db.rooms.find_one(
            {"$or": [{"creator_id": user_id}, {"partner_id": user_id}],
             "status": {"$nin": ["stopped", "cancelled"]}},
            sort=[("created_at", -1)],
        )
        if doc:
            doc["room_id"] = doc.pop("_id")
        return doc

    async def update_room(self, room_id: str, **fields: Any) -> None:
        if not fields:
            return
        await self.db.rooms.update_one({"_id": room_id}, {"$set": fields})

    async def all_active_rooms(self) -> list:
        cursor = self.db.rooms.find({
            "status": {"$in": ["active", "paused", "ready"]},
            "group_id": {"$ne": None},
        })
        out = []
        async for doc in cursor:
            doc["room_id"] = doc.pop("_id")
            out.append(doc)
        return out

    async def remove_partner(self, room_id: str) -> None:
        await self.db.rooms.update_one(
            {"_id": room_id},
            {"$set": {"partner_id": None, "status": "waiting",
                      "group_id": None, "locked": 0}},
        )
        await self.db.history.delete_many({"room_id": room_id})
        await self.db.seen_msgs.delete_many({"room_id": room_id})

    async def close_room(self, room_id: str) -> None:
        await self.db.rooms.update_one(
            {"_id": room_id},
            {"$set": {"status": "cancelled",
                      "stopped_at": dt.datetime.utcnow().isoformat()}},
        )
        await self.db.history.delete_many({"room_id": room_id})
        await self.db.seen_msgs.delete_many({"room_id": room_id})

    # ---- invites -----------------------------------------------------------
    async def create_invite(self, code: str, room_id: str, ttl_minutes: int) -> None:
        now = dt.datetime.utcnow()
        await self.db.invites.replace_one(
            {"_id": code},
            {"_id": code, "code": code, "room_id": room_id,
             "created_at": now.isoformat(),
             "expires_at": (now + dt.timedelta(minutes=ttl_minutes)).isoformat(),
             "used_by": None, "used_at": None},
            upsert=True,
        )

    async def get_valid_invite(self, code: str) -> Optional[dict]:
        doc = await self.db.invites.find_one({"_id": code})
        if not doc:
            return None
        if doc.get("used_by") is not None:
            return None
        exp = dt.datetime.fromisoformat(doc["expires_at"])
        if dt.datetime.utcnow() > exp:
            return None
        return doc

    async def consume_invite(self, code: str, user_id: int) -> None:
        await self.db.invites.update_one(
            {"_id": code},
            {"$set": {"used_by": user_id,
                      "used_at": dt.datetime.utcnow().isoformat()}},
        )

    # ---- sessions ----------------------------------------------------------
    async def save_session(self, user_id: int, encrypted: str) -> None:
        await self.db.sessions.update_one(
            {"user_id": user_id},
            {"$set": {"user_id": user_id, "session_enc": encrypted,
                      "linked_at": dt.datetime.utcnow().isoformat()}},
            upsert=True,
        )

    async def get_session_enc(self, user_id: int) -> Optional[str]:
        doc = await self.db.sessions.find_one({"user_id": user_id})
        return doc["session_enc"] if doc else None

    async def delete_session(self, user_id: int) -> None:
        await self.db.sessions.delete_one({"user_id": user_id})

    async def all_session_user_ids(self) -> list[int]:
        out = []
        async for doc in self.db.sessions.find({}, {"user_id": 1}):
            out.append(doc["user_id"])
        return out

    # ---- settings ----------------------------------------------------------
    async def get_settings(self, room_id: str) -> dict:
        doc = await self.db.settings.find_one({"_id": room_id})
        if doc:
            doc["room_id"] = doc.pop("_id")
        return doc or {}

    async def update_settings(self, room_id: str, **fields: Any) -> None:
        if not fields:
            return
        await self.db.settings.update_one({"_id": room_id}, {"$set": fields})

    # ---- history -----------------------------------------------------------
    async def add_history(self, room_id: str, role: str, text: str,
                          tg_msg_id: Optional[int] = None) -> None:
        await self.db.history.insert_one({
            "room_id": room_id,
            "role": role,
            "text": text,
            "tg_msg_id": tg_msg_id,
            "created_at": dt.datetime.utcnow().isoformat(),
        })

    async def get_history(self, room_id: str, limit: int) -> list:
        cursor = self.db.history.find({"room_id": room_id}).sort("_id", -1).limit(limit)
        docs = [d async for d in cursor]
        docs.reverse()
        return [{"role": d["role"], "text": d["text"],
                 "tg_msg_id": d.get("tg_msg_id")} for d in docs]

    async def get_last_msg_id(self, room_id: str) -> Optional[int]:
        """Last message id in this room (for quote/reply)."""
        doc = await self.db.history.find_one(
            {"room_id": room_id, "tg_msg_id": {"$ne": None}},
            sort=[("_id", -1)],
        )
        return doc.get("tg_msg_id") if doc else None

    async def clear_history(self, room_id: str) -> None:
        await self.db.history.delete_many({"room_id": room_id})

    async def count_history(self, room_id: str) -> int:
        return await self.db.history.count_documents({"room_id": room_id})

    # ---- seen msgs ---------------------------------------------------------
    async def seen_before(self, room_id: str, tg_msg_id: int) -> bool:
        doc = await self.db.seen_msgs.find_one(
            {"room_id": room_id, "tg_msg_id": tg_msg_id})
        return doc is not None

    async def mark_seen(self, room_id: str, tg_msg_id: int) -> None:
        await self.db.seen_msgs.update_one(
            {"room_id": room_id, "tg_msg_id": tg_msg_id},
            {"$setOnInsert": {"room_id": room_id, "tg_msg_id": tg_msg_id}},
            upsert=True,
        )

    # ---- usage -------------------------------------------------------------
    async def incr_usage(self, user_id: int) -> int:
        day = dt.date.today().isoformat()
        doc = await self.db.usage_daily.find_one_and_update(
            {"user_id": user_id, "day": day},
            {"$inc": {"count": 1}},
            upsert=True,
            return_document=True,
        )
        return doc["count"] if doc else 0

    async def usage_today(self, user_id: int) -> int:
        day = dt.date.today().isoformat()
        doc = await self.db.usage_daily.find_one({"user_id": user_id, "day": day})
        return doc["count"] if doc else 0

    # ---- stats -------------------------------------------------------------
    async def room_stats(self, room_id: str) -> dict:
        room = await self.get_room(room_id)
        n = await self.count_history(room_id)
        return {
            "messages": n,
            "a": room["msg_count_a"] if room else 0,
            "b": room["msg_count_b"] if room else 0,
        }

    async def user_rooms(self, user_id: int, limit: int = 10) -> list:
        cursor = self.db.rooms.find(
            {"$or": [{"creator_id": user_id}, {"partner_id": user_id}],
             "status": {"$nin": ["cancelled"]}},
            sort=[("created_at", -1)],
        ).limit(limit)
        out = []
        async for doc in cursor:
            doc["room_id"] = doc.pop("_id")
            out.append(doc)
        return out

    async def global_stats(self) -> dict:
        total_rooms = await self.db.rooms.count_documents(
            {"status": {"$nin": ["cancelled"]}})
        total_msgs = await self.db.history.count_documents({})
        return {"rooms": total_rooms, "messages": total_msgs}
