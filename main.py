"""
main.py — Entry point.

Modes:
  python main.py                -> run the bot + userbot runtime
  python main.py --link <uid>   -> terminal-only account authorization
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

from bot.app import App
from config import CFG
from database.mongo import Database
from userbot.link import interactive_link
from utils.logging import setup_logging


def main() -> None:
    setup_logging()

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--link", type=int, metavar="USER_ID",
        help="Interactively authorize a Telegram account (terminal-only).")
    args = parser.parse_args()

    if args.link:
        missing = [k for k in ("API_ID", "API_HASH") if not os.getenv(k)]
        if missing:
            print("Linking requires:", ", ".join(missing))
            sys.exit(1)
    else:
        missing = [k for k in ("BOT_TOKEN", "API_ID", "API_HASH",
                               "AI_API_KEY") if not os.getenv(k)]
        if missing:
            print("Missing required env vars:", ", ".join(missing))
            sys.exit(1)

    async def runner():
        db = Database(CFG.MONGO_URL, CFG.DB_NAME)
        await db.connect()
        try:
            if args.link:
                await interactive_link(args.link, db)
            else:
                await App().run()
        finally:
            await db.close()

    asyncio.run(runner())


if __name__ == "__main__":
    main()
