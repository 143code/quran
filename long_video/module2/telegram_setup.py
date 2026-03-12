from __future__ import annotations

import argparse
import logging
import os
import uuid

from common.logging_utils import setup_logging

from .config import _load_dotenv
from .telegram_client import TelegramBotClient, extract_text_messages

_load_dotenv()

logger = logging.getLogger(__name__)


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Telegram setup helper (prints chat_ids from recent updates).")
    p.add_argument("--token", type=str, default=os.getenv("TELEGRAM_BOT_TOKEN", ""), help="Bot token")
    p.add_argument("--limit", type=int, default=50, help="How many recent updates to examine")
    return p.parse_args()


def main() -> int:
    run_id = uuid.uuid4().hex[:8]
    setup_logging(
        app_name="telegram_setup",
        run_id=run_id,
        max_bytes=5_000_000,
        backup_count=3,
    )
    try:
        args = _parse_args()
        token = (args.token or "").strip()
        if not token:
            raise SystemExit("Missing TELEGRAM_BOT_TOKEN (or pass --token).")

        client = TelegramBotClient(bot_token=token)
        updates = client.get_updates()
        if args.limit and len(updates) > args.limit:
            updates = updates[-args.limit :]

        msgs = extract_text_messages(updates)
        if not msgs:
            logger.info("No text messages found in recent updates.")
            logger.info("Tip: open your bot chat in Telegram and send 'hi', then rerun.")
            return 0

        by_chat: dict[int, tuple[int, str]] = {}
        for update_id, chat_id, text in msgs:
            by_chat[chat_id] = (update_id, text)

        logger.info("Found chats (set TELEGRAM_CHAT_ID to one of these)")
        for chat_id, (update_id, text) in sorted(by_chat.items(), key=lambda x: x[0]):
            snippet = (text[:120] + "…") if len(text) > 120 else text
            logger.info("chat_id=%s (latest_update_id=%s) text=%r", chat_id, update_id, snippet)

        return 0
    except Exception:
        logger.exception(
            "Telegram setup failed",
            extra={"run_id": run_id},
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

