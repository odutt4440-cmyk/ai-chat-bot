"""
config.py — Environment configuration for AI Conversation Rooms.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from cryptography.fernet import Fernet

log = logging.getLogger("rooms.config")


class Config:
    # ---- Telegram ----
    BOT_TOKEN = os.getenv("BOT_TOKEN", "")
    API_ID = int(os.getenv("API_ID", "0") or 0)
    API_HASH = os.getenv("API_HASH", "")
    OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)

    # ---- MongoDB ----
    MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
    DB_NAME = os.getenv("DB_NAME", "ai_rooms")

    # ---- AI provider ----
    AI_API_KEY = os.getenv("AI_API_KEY", "")
    AI_PROVIDER = os.getenv("AI_PROVIDER", "groq").lower()
    AI_MODEL = os.getenv("AI_MODEL", "")
    AI_BASE_URL = os.getenv("AI_BASE_URL", "")
    MAX_AI_RETRIES = 3
    AI_TIMEOUT = 60

    # ---- Session encryption ----
    SESSION_KEY = os.getenv("SESSION_ENCRYPTION_KEY", "")

    # ---- Room defaults ----
    INVITE_TTL_MINUTES = int(os.getenv("INVITE_TTL_MINUTES", "120"))
    DEFAULT_INTERVAL = int(os.getenv("DEFAULT_INTERVAL", "45"))
    DEFAULT_MAX_MESSAGES = int(os.getenv("DEFAULT_MAX_MESSAGES", "60"))
    DEFAULT_SESSION_MINUTES = int(os.getenv("DEFAULT_SESSION_MINUTES", "60"))
    DEFAULT_MAX_LEN = int(os.getenv("DEFAULT_MAX_LEN", "400"))
    DEFAULT_HISTORY_LEN = int(os.getenv("DEFAULT_HISTORY_LEN", "20"))
    DEFAULT_DAILY_LIMIT = int(os.getenv("DEFAULT_DAILY_LIMIT", "120"))

    # ---- Providers ----
    PROVIDERS = {
        "openai": "https://api.openai.com/v1",
        "groq": "https://api.groq.com/openai/v1",
        "openrouter": "https://openrouter.ai/api/v1",
        "together": "https://api.together.xyz/v1",
        "custom": "",
    }
    DEFAULT_MODELS = {
        "openai": "gpt-4o-mini",
        "groq": "llama-3.3-70b-versatile",
        "openrouter": "openai/gpt-4o-mini",
        "together": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
        "custom": "default",
    }

    @property
    def ai_base(self) -> str:
        return self.AI_BASE_URL or self.PROVIDERS.get(self.AI_PROVIDER, "")

    @property
    def ai_model(self) -> str:
        return self.AI_MODEL or self.DEFAULT_MODELS.get(self.AI_PROVIDER, "gpt-4o-mini")

    @property
    def fernet(self) -> Optional[Fernet]:
        if not self.SESSION_KEY:
            return None
        try:
            return Fernet(self.SESSION_KEY.encode())
        except Exception:
            log.error("SESSION_ENCRYPTION_KEY is not a valid Fernet key.")
            return None


CFG = Config()
