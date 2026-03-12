"""Telegram: send full review + video + poll after AI review; wait for recreate vote."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .config import ShortsConfig

logger = logging.getLogger(__name__)

TELEGRAM_MESSAGE_MAX = 4096


def _load_review_data(cfg: ShortsConfig, short_id: str) -> dict[str, Any] | None:
    """Load review_final.json if present, else latest review_iter_*.json."""
    reviews_dir = cfg.out_dir / "reviews" / short_id
    if not reviews_dir.is_dir():
        return None
    final_path = reviews_dir / "review_final.json"
    if final_path.exists():
        try:
            return json.loads(final_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    iters = sorted(reviews_dir.glob("review_iter_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not iters:
        return None
    try:
        return json.loads(iters[0].read_text(encoding="utf-8"))
    except Exception:
        return None


def format_full_review(cfg: ShortsConfig, short_id: str) -> str | None:
    """Format full review text (scores, engagement, issues, suggestions) for Telegram."""
    data = _load_review_data(cfg, short_id)
    if not data:
        return None
    lines = ["--- Final review ---", ""]
    scores = data.get("scores") or {}
    if scores:
        parts = [f"{k}: {v}" for k, v in sorted(scores.items())]
        lines.append("Scores: " + ", ".join(parts))
    approved = data.get("approved")
    if approved is not None:
        lines.append(f"Approved: {approved}")
    engagement = data.get("engagement")
    if isinstance(engagement, dict) and engagement:
        parts = []
        if "estimated_retention_pct" in engagement:
            parts.append(f"retention: {engagement['estimated_retention_pct']}%")
        if "shareability_score" in engagement:
            parts.append(f"shareability: {engagement['shareability_score']}")
        if "hook_stop_scroll" in engagement:
            parts.append(f"hook_stop_scroll: {engagement['hook_stop_scroll']}")
        if "replay_likelihood" in engagement:
            parts.append(f"replay_likelihood: {engagement['replay_likelihood']}")
        if parts:
            lines.append("Engagement: " + ", ".join(parts))
    issues = data.get("issues") or []
    if issues:
        lines.append("")
        lines.append("Issues:")
        for i, issue in enumerate(issues, 1):
            lines.append(f"  {i}. {issue}")
    suggestions = data.get("suggestions") or []
    if suggestions:
        lines.append("")
        lines.append("Suggestions:")
        for i, s in enumerate(suggestions, 1):
            action = s.get("action", "") if isinstance(s, dict) else str(s)
            area = (s.get("area", "") or "") if isinstance(s, dict) else ""
            priority = (s.get("priority", "") or "") if isinstance(s, dict) else ""
            line = f"  {i}. [{area}] {action}"
            if priority:
                line += f" (priority: {priority})"
            lines.append(line)
    return "\n".join(lines).strip() or None


def _send_text_chunks(client: Any, chat_id: str | int, text: str, max_len: int = TELEGRAM_MESSAGE_MAX) -> None:
    while text:
        chunk = text[:max_len] if len(text) > max_len else text
        if len(text) > max_len:
            text = text[max_len:]
        else:
            text = ""
        if chunk.strip():
            client.send_message(chat_id=chat_id, text=chunk)


def send_review_video_and_poll(
    cfg: ShortsConfig,
    short_id: str,
    video_path: Path,
    *,
    chat_id: str | int,
) -> str | None:
    """
    Send full review (chunked), video with short caption, and poll.
    Returns poll_id if sent, None if Telegram not configured or send failed.
    """
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id_str = str(chat_id).strip()
    if not bot_token or not chat_id_str:
        return None
    if not video_path.exists() or video_path.stat().st_size == 0:
        return None
    try:
        from long_video.module2.telegram_client import TelegramBotClient

        client = TelegramBotClient(bot_token=bot_token)
        review_text = format_full_review(cfg, short_id)
        if review_text:
            _send_text_chunks(client, chat_id, review_text)
            logger.info("Sent full review to Telegram for %s", short_id)
        overall = None
        data = _load_review_data(cfg, short_id)
        if data and isinstance(data.get("scores"), dict):
            overall = data["scores"].get("overall")
        caption = f"{short_id}"
        if overall is not None:
            caption += f" — Review: {overall}/10"
        client.send_video(chat_id=chat_id, video_path=video_path, caption=caption)
        logger.info("Sent video to Telegram: %s", video_path.name)
        result = client.send_poll(
            chat_id=chat_id,
            question="Should I recreate another video?",
            options=["Yes", "No"],
        )
        res = result.get("result")
        if isinstance(res, dict):
            poll = res.get("poll")
            if isinstance(poll, dict) and "id" in poll:
                poll_id = poll["id"]
                logger.info("Sent poll to Telegram (poll_id=%s)", poll_id)
                return str(poll_id)
    except Exception as e:
        logger.warning("Telegram send_review_video_and_poll failed: %s", e)
    return None


def wait_for_recreate_answer(
    chat_id: str | int,
    poll_id: str,
    timeout_s: int,
    state_path: Path,
    *,
    poll_interval_s: float = 2.0,
) -> str:
    """Wait for poll vote. Returns 'yes', 'no', or 'timeout'."""
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not bot_token:
        return "timeout"
    try:
        from long_video.module2.telegram_client import TelegramBotClient

        client = TelegramBotClient(bot_token=bot_token)
        return client.wait_for_poll_answer(
            chat_id=chat_id,
            poll_id=poll_id,
            timeout_s=timeout_s,
            state_path=state_path,
            poll_interval_s=poll_interval_s,
        )
    except Exception as e:
        logger.warning("Telegram wait_for_recreate_answer failed: %s", e)
        return "timeout"
