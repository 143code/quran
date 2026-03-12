from __future__ import annotations

import argparse
import json
import logging
import os
import uuid
from pathlib import Path

from common.logging_utils import set_log_context, setup_logging

from .config import Module2Config, default_config
from .pipeline import generate_tts_sample, run_module2
from .telegram_client import TelegramBotClient, poll_for_feedback, save_state


def _parse_args() -> argparse.Namespace:
    cfg = default_config()
    p = argparse.ArgumentParser(description="Module 2: Generate audio (Google TTS) + images (Imagen 3)")
    p.add_argument("--input", type=Path, default=cfg.input_path, help="Path to Module 1 segments.json")
    p.add_argument("--outdir", type=Path, default=cfg.out_dir, help="Output directory for module2 assets")

    p.add_argument("--gcp-project", type=str, default=cfg.gcp_project, help="GCP project ID (optional)")
    p.add_argument("--vertex-location", type=str, default=cfg.vertex_location, help="Vertex AI location (region)")

    p.add_argument("--language-code", type=str, default=cfg.language_code, help="TTS language code (e.g., en-US)")
    p.add_argument("--voice-name", type=str, default=cfg.voice_name, help="TTS voice name (optional)")
    p.add_argument("--tts-sample-rate", type=int, default=cfg.tts_sample_rate_hz, help="TTS sample rate (Hz)")

    p.add_argument("--imagen-model", type=str, default=cfg.imagen_model, help="Imagen model name")
    p.add_argument("--aspect-ratio", type=str, default=cfg.image_aspect_ratio, help="Imagen aspect ratio (e.g., 16:9)")
    p.add_argument(
        "--safety-filter-level",
        type=str,
        default=cfg.safety_filter_level,
        help="Imagen safety filter level (e.g., block_some)",
    )
    p.add_argument(
        "--person-generation",
        type=str,
        default=cfg.person_generation,
        help="Imagen person generation setting (e.g., allow_adult)",
    )

    p.add_argument("--limit-scenes", type=str, default="", help="Comma-separated segment_ids to generate")
    p.add_argument("--skip-audio", action="store_true", help="Skip TTS generation")
    p.add_argument("--skip-visuals", action="store_true", help="Skip image generation")
    p.add_argument("--dry-run", action="store_true", help="No API calls; write planned manifest only")
    p.add_argument("--concurrency", type=int, default=1, help="Number of scenes to process concurrently")

    # Telegram workflow (optional)
    p.add_argument("--telegram", action="store_true", help="Enable Telegram sample + feedback workflow")
    p.add_argument("--no-telegram", action="store_true", help="Disable Telegram even if env vars are set")
    p.add_argument(
        "--telegram-sample-scene",
        type=str,
        default="intro",
        help="Segment id to use for the Telegram voice sample",
    )
    p.add_argument(
        "--telegram-wait-seconds",
        type=int,
        default=300,
        help="How long to poll Telegram for feedback reply",
    )
    return p.parse_args()


logger = logging.getLogger(__name__)


def main() -> int:
    run_id = uuid.uuid4().hex[:8]
    setup_logging(
        app_name="long_video_module2",
        run_id=run_id,
        max_bytes=10_000_000,
        backup_count=5,
    )
    try:
        args = _parse_args()
        set_log_context(module="module2", input_path=str(args.input))

        limit = {s.strip() for s in args.limit_scenes.split(",") if s.strip()} or None

        cfg = Module2Config(
            project_root=default_config().project_root,
            input_path=args.input,
            out_dir=args.outdir,
            gcp_project=args.gcp_project,
            vertex_location=args.vertex_location,
            language_code=args.language_code,
            voice_name=args.voice_name,
            tts_sample_rate_hz=args.tts_sample_rate,
            imagen_model=args.imagen_model,
            image_aspect_ratio=args.aspect_ratio,
            safety_filter_level=args.safety_filter_level,
            person_generation=args.person_generation,
        )

        # Telegram: if env vars are present, enable unless explicitly disabled.
        bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        telegram_enabled = (args.telegram or (bot_token and chat_id)) and not args.no_telegram

        if telegram_enabled:
            if not bot_token or not chat_id:
                raise SystemExit(
                    "Telegram enabled but TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID are missing. "
                    "Run: python -m long_video.module2.telegram_setup"
                )

            telegram_dir = args.outdir / "telegram"
            sample_path = telegram_dir / f"{args.telegram_sample_scene}.mp3"
            state_path = telegram_dir / "telegram_state.json"
            feedback_path = telegram_dir / "telegram_feedback.json"

            sample_path, narration = generate_tts_sample(
                cfg=cfg,
                segments_path=args.input,
                out_path=sample_path,
                sample_segment_id=args.telegram_sample_scene,
                dry_run=args.dry_run,
            )

            if not args.dry_run:
                client = TelegramBotClient(bot_token=bot_token)
                caption = (
                    "Voice sample generated. Please reply with feedback:\n"
                    "- Calmness (1-10)\n"
                    "- Clarity (1-10)\n"
                    "- Pacing (too slow/ok/too fast)\n"
                    "- Overall preference / changes\n"
                )
                client.send_audio(
                    chat_id=chat_id,
                    audio_path=sample_path,
                    caption=caption,
                    title=f"Bible narration sample ({args.telegram_sample_scene})",
                    performer="Bible narration",
                )

                reply = poll_for_feedback(
                    client=client,
                    chat_id=chat_id,
                    state_path=state_path,
                    timeout_s=args.telegram_wait_seconds,
                )
                feedback_path.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    "sample_scene": args.telegram_sample_scene,
                    "sample_path": str(sample_path),
                    "narration_text": narration,
                    "reply_text": reply,
                }
                feedback_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        manifest_path = run_module2(
            cfg=cfg,
            input_path=args.input,
            out_dir=args.outdir,
            limit_scenes=limit,
            skip_audio=args.skip_audio,
            skip_visuals=args.skip_visuals,
            dry_run=args.dry_run,
            concurrency=args.concurrency,
            audio_ext="wav",
        )
        logger.info("Wrote manifest to %s", manifest_path)
        return 0
    except Exception:
        logger.exception(
            "Module 2 pipeline failed",
            extra={"run_id": run_id},
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

