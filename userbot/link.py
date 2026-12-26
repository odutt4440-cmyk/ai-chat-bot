"""
userbot/link.py — Terminal-only account authorization (--link).

OTP/2FA are read via getpass and never stored/logged. Only a Fernet-encrypted
StringSession is saved in MongoDB.
"""
from __future__ import annotations

import getpass

from telethon import TelegramClient
from telethon.errors import (
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
)
from telethon.sessions import StringSession

from config import CFG
from database.mongo import Database


async def interactive_link(user_id: int, db: Database) -> None:
    if not CFG.fernet:
        print("Set SESSION_ENCRYPTION_KEY (a Fernet key) before linking accounts.")
        print('Generate one with: python -c "from cryptography.fernet import Fernet; '
              'print(Fernet.generate_key().decode())"')
        return

    print(f"Linking Telegram account for user id {user_id}.")
    print("Use a session ONLY for the account that owns this Telegram user id.")
    phone = input("Phone number (international format): ").strip()

    client = TelegramClient(StringSession(), CFG.API_ID, CFG.API_HASH)
    await client.connect()
    try:
        sent = await client.send_code_request(phone)
        code = getpass.getpass("Telegram login code (hidden input): ").strip()
        try:
            await client.sign_in(phone, code, phone_code_hash=sent.phone_code_hash)
        except SessionPasswordNeededError:
            pwd = getpass.getpass("Two-step verification password (hidden input): ")
            await client.sign_in(password=pwd)

        session_str = client.session.save()
        encrypted = CFG.fernet.encrypt(session_str.encode()).decode()
        await db.save_session(user_id, encrypted)
        me = await client.get_me()
        await db.upsert_user(user_id, me.username)
        print(f"✅ Account linked and encrypted session stored for user id {user_id}.")
        if me.id != user_id:
            print(f"⚠️ WARNING: linked account id is {me.id}, not {user_id}. "
                  "Store the session under the correct user id.")
    except (PhoneCodeInvalidError, PhoneCodeExpiredError):
        print("❌ Invalid or expired code. Nothing was stored.")
    finally:
        await client.disconnect()
