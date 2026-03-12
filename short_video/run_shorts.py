"""CLI entry point for the short video module.

Usage:
    python -m short_video.run_shorts                          # scripts only
    python -m short_video.run_shorts --generate-assets        # scripts + TTS + images
    python -m short_video.run_shorts --render                 # render existing assets to MP4
    python -m short_video.run_shorts --full-pipeline          # scripts + assets + video
    python -m short_video.run_shorts --review                 # review existing rendered videos
    python -m short_video.run_shorts --auto-improve           # review + fix + re-render loop
    python -m short_video.run_shorts --full-pipeline --review # end-to-end with review
    python -m short_video.run_shorts --dry-run --limit 3      # template-only, no API calls
    python -m short_video.run_shorts --grok-videos            # animate images via Grok Imagine
    python -m short_video.run_shorts --grok-videos --force    # force regeneration of Grok videos
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import uuid
from dataclasses import asdict as dc_asdict
from pathlib import Path

from common.logging_utils import set_log_context, setup_logging

from .config import FORMAT_TYPES, ShortsConfig, default_config
from .intake import load_shorts_inputs
from .output import build_manifest, write_manifest, _estimate_caption_segments
from .script_gen import generate_short
from .video_utils import get_latest_video_path, get_short_output_dir

logger = logging.getLogger(__name__)


def _parse_args() -> argparse.Namespace:
    cfg = default_config()
    p = argparse.ArgumentParser(
        description="Short video: Generate YouTube Shorts from Quran segments",
    )

    # --- I/O ---
    p.add_argument(
        "--input",
        type=Path,
        default=cfg.input_path,
        help=(
            "Path to segments.json (default: Module 1 output). "
            "For custom shorts, place segments.json under output/shorts/<folder>/ "
            "and pass that path here, or use --use-local-segments with --outdir."
        ),
    )
    p.add_argument("--outdir", type=Path, default=cfg.out_dir,
                    help="Output folder name or path; always placed under output/shorts/")
    p.add_argument(
        "--use-local-segments",
        action="store_true",
        help=(
            "When set, if a file segments.json exists under the resolved shorts "
            "output folder (output/shorts/<folder>/segments.json), use that as "
            "the input instead of the global output/segments.json."
        ),
    )
    p.add_argument(
        "--short-details",
        type=str,
        default="",
        help=(
            "Description used to create a dedicated per-short output folder "
            "under the base output directory, named as "
            "minute_HH_dd_mm_Short_Details."
        ),
    )

    # --- Script generation ---
    p.add_argument("--formats", type=str, default=",".join(FORMAT_TYPES),
                    help="Comma-separated format types")
    p.add_argument("--duration", type=int, default=cfg.duration_target_s,
                    help="Target duration in seconds (30, 45, or 60)")
    p.add_argument("--llm-provider", type=str, default=cfg.llm_provider,
                    help="LLM provider: gemini, openai, or none")
    p.add_argument("--llm-model", type=str, default=cfg.llm_model,
                    help="LLM model name")
    p.add_argument("--voice-style", type=str, default=cfg.voice_style,
                    help="Voice style hint: calming, authoritative, dramatic")
    p.add_argument("--cta", type=str, default=cfg.cta_default,
                    help="Default call-to-action text")
    p.add_argument("--no-llm", action="store_true",
                    help="Disable LLM enrichment; use templates only")
    p.add_argument("--limit", type=int, default=1,
                    help="Number of shorts to generate (default: 1, only one short per run)")

    # --- Pipeline stages ---
    p.add_argument("--reset-shorts", action="store_true",
                    help="Delete manifest, assets, grok_videos, videos, reviews; then run requested stages")
    p.add_argument("--from-scratch", action="store_true",
                    help="Same as --reset-shorts --full-pipeline; regenerate script, assets, Grok videos, render")
    p.add_argument("--generate-assets", action="store_true",
                    help="After scripts, generate TTS audio + Imagen images")
    p.add_argument("--render", action="store_true",
                    help="Render existing assets to MP4 videos")
    p.add_argument("--full-pipeline", action="store_true",
                    help="Run all stages: scripts -> assets -> video")
    p.add_argument("--dry-run", action="store_true",
                    help="No API calls; template-only scripts, planned assets")

    # --- Asset generation options ---
    p.add_argument("--skip-audio", action="store_true",
                    help="Skip TTS audio generation")
    p.add_argument("--skip-images", action="store_true",
                    help="Skip Imagen image generation")
    p.add_argument("--force", action="store_true",
                    help="Force regeneration of cached assets")

    # --- TTS overrides ---
    p.add_argument("--language-code", type=str, default=cfg.language_code)
    p.add_argument("--voice-name", type=str, default=cfg.voice_name,
                    help="Google TTS voice (default: en-US-Casual-K)")
    p.add_argument("--tts-speaking-rate", type=float, default=cfg.tts_speaking_rate,
                    help="TTS speaking rate, 1.0=normal (default: 0.75 meditative)")
    p.add_argument("--tts-sample-rate", type=int, default=cfg.tts_sample_rate_hz)

    # --- Imagen overrides ---
    p.add_argument("--imagen-model", type=str, default=cfg.imagen_model)
    p.add_argument("--safety-filter-level", type=str, default=cfg.safety_filter_level)
    p.add_argument("--person-generation", type=str, default=cfg.person_generation)

    # --- Render overrides ---
    p.add_argument("--bg-music", type=str, default=cfg.bg_music_path,
                    help="Path to background music file (MP3/WAV)")
    p.add_argument("--bg-music-volume", type=float, default=cfg.bg_music_volume,
                    help="Background music volume (0.0-1.0, default: 0.15)")
    p.add_argument("--no-ken-burns", action="store_true",
                    help="Disable Ken Burns zoom/pan on images")

    # --- Review agent ---
    p.add_argument("--review", action="store_true",
                    help="Review rendered videos with AI agent")
    p.add_argument("--auto-improve", action="store_true",
                    help="Review + auto-fix + re-render loop (implies --review)")
    p.add_argument("--quality-threshold", type=int, default=cfg.quality_threshold,
                    help="Minimum overall score (1-10) to auto-approve (default: 8)")
    p.add_argument("--max-iterations", type=int, default=cfg.max_review_iterations,
                    help="Max review improvement iterations (default: 5)")

    # --- Visual workflow ---
    p.add_argument("--continuous-visuals", action="store_true",
                    help="One image only; chain clips from last frame of previous (Grok animate)")
    p.add_argument("--telegram-approval", action="store_true",
                    help="Send visual plan + first-image options to Telegram and wait for reply (hard gate)")
    p.add_argument("--telegram-wait", type=int, default=cfg.telegram_wait_seconds,
                    help="Telegram poll timeout in seconds (default: 600)")
    p.add_argument("--with-outro", action="store_true",
                    help="Append branded outro clip (shorts_end.mp4) at the end of each short")
    p.add_argument("--outro-path", type=Path, default=None,
                    help="Custom outro clip path (overrides default short_video/assets/shorts_end.mp4)")

    # --- Grok video generation (browser automation) ---
    p.add_argument("--grok-videos", action="store_true",
                    help="Animate images into video clips via Grok Imagine")
    p.add_argument("--grok-timeout", type=int, default=cfg.grok_timeout_per_video_s,
                    help="Timeout per video generation in seconds (default: 300)")
    p.add_argument("--grok-headless", action="store_true",
                    help="Run Grok browser in headless mode (default: visible)")
    p.add_argument("--grok-duration", type=str, default="6s",
                    choices=["6s", "10s"],
                    help="Grok video duration (default: 6s)")
    p.add_argument("--grok-resolution", type=str, default="480p",
                    choices=["480p", "720p"],
                    help="Grok video resolution (default: 480p)")
    p.add_argument("--grok-aspect-ratio", type=str, default="9:16",
                    choices=["2:3", "3:2", "1:1", "9:16", "16:9"],
                    help="Grok video aspect ratio (default: 9:16)")
    p.add_argument("--grok-limit", type=int, default=0,
                    help="Max videos per short (0 = all images, 1 = first only)")

    p.add_argument("--send-telegram-only", action="store_true",
                    help="Send existing rendered video(s) to Telegram (no render); uses first short")

    return p.parse_args()


def _build_config(args: argparse.Namespace) -> ShortsConfig:
    use_llm = not (args.no_llm or args.dry_run)
    provider = "none" if not use_llm else args.llm_provider
    defaults = default_config()

    # All shorts output lives under output/shorts/<folder_name>.
    shorts_base = defaults.project_root / "output" / "shorts"
    short_details = getattr(args, "short_details", "") or ""
    if short_details.strip():
        out_dir = get_short_output_dir(shorts_base, short_details)
    elif args.outdir.resolve() != defaults.out_dir.resolve():
        # User passed --outdir (e.g. output/shorts_david_goliath): use that name under output/shorts/
        out_dir = shorts_base / args.outdir.name
        out_dir.mkdir(parents=True, exist_ok=True)
    else:
        out_dir = shorts_base

    # Allow per-short segments.json co-located with the shorts folder.
    # When --use-local-segments is supplied and a segments.json exists under
    # the resolved shorts output directory, prefer that over the global
    # Module 1 output. This keeps each custom short self-contained:
    #
    #   output/shorts/shorts_genesis3_where_art_thou/
    #       segments.json        # local input for this short only
    #       shorts_manifest.json
    #       assets/
    #       videos/
    #
    local_segments = out_dir / "segments.json"
    if getattr(args, "use_local_segments", False) and local_segments.exists():
        input_path = local_segments
    else:
        input_path = args.input

    return ShortsConfig(
        project_root=defaults.project_root,
        input_path=input_path,
        out_dir=out_dir,
        format_types=tuple(f.strip() for f in args.formats.split(",") if f.strip()),
        llm_provider=provider,
        llm_model=args.llm_model,
        duration_target_s=args.duration,
        duration_max_s=defaults.duration_max_s,
        voice_style=args.voice_style,
        cta_default=args.cta,
        gcp_project=defaults.gcp_project,
        vertex_location=defaults.vertex_location,
        language_code=args.language_code,
        voice_name=args.voice_name,
        tts_speaking_rate=args.tts_speaking_rate,
        tts_sample_rate_hz=args.tts_sample_rate,
        imagen_model=args.imagen_model,
        safety_filter_level=args.safety_filter_level,
        person_generation=args.person_generation,
        bg_music_path=args.bg_music,
        bg_music_volume=args.bg_music_volume,
        ken_burns_enabled=not args.no_ken_burns,
        review_enabled=args.review or args.auto_improve or defaults.review_enabled,
        quality_threshold=args.quality_threshold,
        max_review_iterations=args.max_iterations,
        continuous_visuals=args.continuous_visuals or defaults.continuous_visuals,
        telegram_approval_enabled=getattr(args, "telegram_approval", False),
        telegram_wait_seconds=getattr(args, "telegram_wait", defaults.telegram_wait_seconds),
        telegram_step_updates=defaults.telegram_step_updates,
        outro_enabled=defaults.outro_enabled or getattr(args, "with_outro", False),
        outro_path=(args.outro_path if getattr(args, "outro_path", None) else defaults.outro_path),
        outro_crossfade_s=defaults.outro_crossfade_s,
        grok_browser_profile=defaults.grok_browser_profile,
        grok_timeout_per_video_s=args.grok_timeout,
        grok_headless=args.grok_headless,
        grok_telegram_moderation_enabled=defaults.grok_telegram_moderation_enabled,
        grok_moderation_max_rounds=defaults.grok_moderation_max_rounds,
        strict_grok_required=defaults.strict_grok_required,
        max_grok_attempts_per_clip=defaults.max_grok_attempts_per_clip,
    )


def _reset_shorts_data(cfg: ShortsConfig) -> None:
    """Delete manifest, assets, grok_videos, videos, reviews (keeps music/)."""
    out = cfg.out_dir
    for name in ("shorts_manifest.json", "grok_generation_summary.json"):
        p = out / name
        if p.exists():
            p.unlink()
            logger.info("Deleted %s", p)
    for name in ("assets", "grok_videos", "videos", "reviews"):
        d = out / name
        if d.is_dir():
            shutil.rmtree(d)
            logger.info("Deleted %s/", d)
    logger.info("Reset shorts data (music/ preserved)")


def _run_scripts(cfg: ShortsConfig, args: argparse.Namespace) -> Path:
    """Stage 1: Generate script manifest."""
    set_log_context(stage="script_gen")
    use_llm = not (args.no_llm or args.dry_run)
    limit = 1 if (args.limit <= 0 or args.limit > 1) else args.limit

    logger.info("=== Stage 1: Script generation ===")
    logger.info("Loading segments from %s", cfg.input_path)
    inputs = load_shorts_inputs(cfg.input_path, cfg.format_types)
    inputs = inputs[: limit]
    logger.info("Prepared %d short inputs across formats: %s",
                len(inputs), ", ".join(cfg.format_types))

    scripts = []
    for i, inp in enumerate(inputs, 1):
        set_log_context(short_id=inp.input_id)
        logger.info("[%d/%d] Generating %s: %s",
                    i, len(inputs), inp.format_type, inp.input_id)
        try:
            script = generate_short(inp, cfg, use_llm=use_llm)
            scripts.append(script)
        except Exception:
            logger.exception("Failed to generate short %s", inp.input_id)

    config_summary = {
        "format_types": list(cfg.format_types),
        "llm_provider": cfg.llm_provider,
        "llm_model": cfg.llm_model,
        "duration_target_s": cfg.duration_target_s,
        "voice_style": cfg.voice_style,
        "aspect_ratio": cfg.aspect_ratio,
        "cta_default": cfg.cta_default,
    }

    manifest = build_manifest(
        source_path=cfg.input_path,
        out_dir=cfg.out_dir,
        config_summary=config_summary,
        scripts=scripts,
    )

    manifest_path = cfg.out_dir / "shorts_manifest.json"
    write_manifest(path=manifest_path, manifest=manifest)
    logger.info("Wrote %d shorts to %s", len(scripts), manifest_path)
    return manifest_path


def _run_assets(
    cfg: ShortsConfig,
    args: argparse.Namespace,
    manifest_path: Path,
    short_ids: set[str] | None = None,
    force: bool | None = None,
) -> tuple[int, int]:
    """Stage 2: Generate TTS audio + Imagen images. Returns (generated, total)."""
    from .asset_gen import run_asset_generation

    set_log_context(stage="asset_gen")
    if short_ids:
        for sid in short_ids:
            set_log_context(short_id=sid)
            break
    logger.info("=== Stage 2: Asset generation ===")
    use_force = force if force is not None else args.force
    results = run_asset_generation(
        cfg=cfg,
        manifest_path=manifest_path,
        short_ids=short_ids,
        skip_audio=args.skip_audio,
        skip_images=args.skip_images,
        dry_run=args.dry_run,
        force=use_force,
    )
    generated = sum(1 for r in results if r.status == "generated")
    logger.info("Assets: %d generated, %d total", generated, len(results))
    return generated, len(results)


def _run_render(
    cfg: ShortsConfig,
    manifest_path: Path,
    short_ids: set[str] | None = None,
) -> list[Path]:
    """Stage 4: Render MP4 videos. Returns list of rendered output paths."""
    from .render import run_render

    set_log_context(stage="render")
    if short_ids:
        for sid in short_ids:
            set_log_context(short_id=sid)
            break
    logger.info("=== Stage 4: Video render ===")
    rendered = run_render(
        cfg=cfg,
        manifest_path=manifest_path,
        short_ids=short_ids,
    )
    logger.info("Rendered %d videos", len(rendered))
    return rendered


def _run_grok_videos(cfg: ShortsConfig, args: argparse.Namespace, manifest_path: Path) -> tuple[int, int]:
    """Stage 5: Animate images into video clips via Grok Imagine. Returns (generated, total)."""
    from .grok_video_gen import run_grok_video_generation

    set_log_context(stage="grok_videos")
    logger.info("=== Stage 5: Grok video generation ===")
    results = run_grok_video_generation(
        cfg=cfg,
        manifest_path=manifest_path,
        force=args.force,
        duration=args.grok_duration,
        resolution=args.grok_resolution,
        aspect_ratio=args.grok_aspect_ratio,
        limit=args.grok_limit,
    )
    generated = sum(1 for r in results if r.status == "generated")

    if results:
        meta = results[0]
        videos = meta.videos or []
        counts_by_status: dict[str, int] = {}
        for v in videos:
            st = v.get("status", "unknown")
            counts_by_status[st] = counts_by_status.get(st, 0) + 1
        logger.info(
            "Grok summary for %s: status=%s, %s",
            meta.short_id,
            meta.status,
            ", ".join(f"{k}={v}" for k, v in sorted(counts_by_status.items())),
        )
        if meta.status != "generated" or meta.errors:
            logger.warning(
                "Grok partial/errored for %s: status=%s, errors=%d",
                meta.short_id,
                meta.status,
                len(meta.errors),
            )

    logger.info("Grok videos: %d generated, %d total", generated, len(results))
    return generated, len(results)


def _run_review(
    cfg: ShortsConfig,
    manifest_path: Path,
    auto_improve: bool,
    short_ids: set[str] | None = None,
) -> tuple[int, int]:
    """Stage 4: AI review (and optional improvement loop). Returns (approved, total)."""
    from .review_agent import run_review

    set_log_context(stage="review")
    if short_ids:
        for sid in short_ids:
            set_log_context(short_id=sid)
            break
    logger.info("=== Stage 4: AI Review ===")
    results = run_review(
        cfg=cfg,
        manifest_path=manifest_path,
        short_ids=short_ids,
        auto_improve=auto_improve,
    )
    approved = sum(1 for r in results if r.approved)
    logger.info("Review complete: %d/%d approved (threshold: %d/10)",
                approved, len(results), cfg.quality_threshold)
    return approved, len(results)


def _first_short_id(manifest_path: Path) -> str | None:
    """Return the first short id in the manifest, or None."""
    if not manifest_path.exists():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        shorts = manifest.get("shorts", {})
        return next(iter(shorts), None)
    except Exception:
        return None


TELEGRAM_CAPTION_MAX = 1024
TELEGRAM_MESSAGE_MAX = 4096


def _short_id_from_path_stem(stem: str) -> str:
    """Strip trailing timestamp (_YYYY-MM-DD_HH-MM-SS) or _V2, _V3 etc. to get short_id."""
    stem = re.sub(r"_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$", "", stem)
    return re.sub(r"_V\d+$", "", stem) or stem


def _build_telegram_caption(
    short_data: dict,
    path: Path,
    review_score_line: str | None = None,
) -> str:
    """Build description + hashtags + reach advice for Telegram (max 1024 chars). Optionally append review score."""
    source_ref = short_data.get("source_ref", "").strip()
    cta = (short_data.get("cta_text") or "Subscribe for daily Quran.").strip()
    closing = (short_data.get("closing_text") or "").strip()
    book = source_ref.split()[0] if source_ref else "Quran"
    line1 = f"{source_ref}" if source_ref else path.stem
    if closing and len(line1) < 60:
        line1 = f"{line1} — {closing[:80]}" if source_ref else closing[:100]
    line2 = cta
    hashtags = (
        "#Quran #QuranVerse #VerseOfTheDay #Faith #DailyVerse #Shorts #IslamicContent #Allah "
        f"#{book}"
    )
    reach = "Like, comment & turn on notifications for more. Share with someone who needs this today."
    caption = f"{line1}\n\n{line2}\n\n{hashtags}\n\n{reach}"
    if review_score_line:
        caption = f"{caption}\n\n{review_score_line}"
    if len(caption) > TELEGRAM_CAPTION_MAX:
        caption = caption[: TELEGRAM_CAPTION_MAX - 3] + "..."
    return caption


def _load_review_score_line(cfg: ShortsConfig, short_id: str) -> str | None:
    """Load review_final.json for short_id and return a one-line score string, or None."""
    review_path = cfg.out_dir / "reviews" / short_id / "review_final.json"
    if not review_path.exists():
        return None
    try:
        data = json.loads(review_path.read_text(encoding="utf-8"))
        scores = data.get("scores") or {}
        overall = scores.get("overall")
        if overall is not None:
            return f"Review score: {overall}/10"
        v = scores.get("visual_quality")
        a = scores.get("audio_clarity")
        if v is not None or a is not None:
            parts = []
            if v is not None:
                parts.append(f"visual {v}/10")
            if a is not None:
                parts.append(f"audio {a}/10")
            return "Review: " + ", ".join(parts)
    except Exception:
        pass
    return None


def _format_full_review_for_telegram(cfg: ShortsConfig, short_id: str) -> str | None:
    """Load review_final.json and return formatted full review text, or None if missing."""
    review_path = cfg.out_dir / "reviews" / short_id / "review_final.json"
    if not review_path.exists():
        return None
    try:
        data = json.loads(review_path.read_text(encoding="utf-8"))
        lines = ["--- Final review ---", ""]
        scores = data.get("scores") or {}
        if scores:
            parts = [f"{k}: {v}" for k, v in sorted(scores.items())]
            lines.append("Scores: " + ", ".join(parts))
        approved = data.get("approved")
        if approved is not None:
            lines.append(f"Approved: {approved}")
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
    except Exception:
        return None


def _adjust_audio_and_visuals_based_on_duration(
    cfg: ShortsConfig,
    manifest_path: Path,
    short_ids: set[str] | None = None,
) -> None:
    """Regenerate over-long scripts/TTS and set 8-10 Grok clips based on actual audio."""
    if not manifest_path.exists():
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return

    shorts: dict[str, dict] = manifest.get("shorts", {}) or {}
    if not shorts:
        return

    assets_dir = cfg.out_dir / "assets"
    ids = short_ids if short_ids else set(shorts.keys())
    duration_max = getattr(cfg, "duration_max_s", cfg.duration_target_s)

    # Lazy-load inputs only if we need to regenerate any scripts.
    inputs_by_id: dict[str, Any] | None = None

    # First pass: for any short with audio > duration_max, regenerate full script + TTS.
    for sid in ids:
        meta_path = assets_dir / sid / "assets_meta.json"
        if not meta_path.exists() or sid not in shorts:
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        audio_duration = meta.get("audio_duration_s")
        if not isinstance(audio_duration, (int, float)):
            continue
        if audio_duration <= duration_max:
            continue

        # Load inputs on demand.
        if inputs_by_id is None:
            inputs = load_shorts_inputs(cfg.input_path, cfg.format_types)
            inputs_by_id = {inp.input_id: inp for inp in inputs}
        inp = inputs_by_id.get(sid) if inputs_by_id is not None else None
        if inp is None:
            logger.warning("Cannot regenerate script for %s: no ShortsInput found", sid)
            continue

        # Target duration for regen: mid-point of target and max (e.g. ~52s for 45–60).
        duration_mid = int(round((cfg.duration_target_s + duration_max) / 2))
        logger.info(
            "Audio for %s is %.1fs (> %ds). Regenerating script for ~%ds.",
            sid,
            audio_duration,
            duration_max,
            duration_mid,
        )

        # Regenerate script with tighter duration target.
        new_script = generate_short(inp, cfg, duration_override_s=duration_mid)
        shorts[sid] = dc_asdict(new_script)

        # Regenerate TTS audio with the new narration.
        from .asset_gen import regenerate_audio_for_short  # local import to avoid cycles

        audio_path, new_duration = regenerate_audio_for_short(
            short_id=sid,
            narration_text=new_script.narration_text,
            assets_dir=assets_dir,
            cfg=cfg,
        )
        meta["audio_path"] = str(audio_path)
        meta["audio_duration_s"] = new_duration

        # Recompute caption segments using the actual new duration.
        effective_duration = int(round(new_duration or duration_mid))
        captions = _estimate_caption_segments(new_script.narration_text, effective_duration)
        shorts[sid]["caption_segments"] = [dc_asdict(c) for c in captions]

        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    # Second pass: for every short, set n_clips = 8-10 from actual audio and trim prompts/meta.
    clip_base = getattr(cfg, "grok_clip_duration_s", 6)
    for sid in ids:
        meta_path = assets_dir / sid / "assets_meta.json"
        if not meta_path.exists() or sid not in shorts:
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        audio_duration = meta.get("audio_duration_s")
        if not isinstance(audio_duration, (int, float)) or audio_duration <= 0:
            continue

        # Derive clip count from audio length and clamp to [8, 10].
        if clip_base > 0:
            n_clips = int(round(audio_duration / clip_base))
        else:
            n_clips = 8
        n_clips = max(8, min(10, n_clips))

        short = shorts.get(sid) or {}
        prompts = short.get("visual_prompts") or []
        if not isinstance(prompts, list) or not prompts:
            continue

        n = min(n_clips, len(prompts))
        short["visual_prompts"] = prompts[:n]

        visual_durs = meta.get("visual_durations_s") or []
        if not isinstance(visual_durs, list):
            visual_durs = []
        if len(visual_durs) < n:
            # Pad missing durations with the base clip duration.
            visual_durs = visual_durs + [float(clip_base)] * (n - len(visual_durs))
        meta["visual_durations_s"] = visual_durs[:n]

        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    manifest["shorts"] = shorts
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _send_step_update(
    cfg: ShortsConfig,
    step_name: str,
    details: dict,
) -> None:
    """Send a short status message to Telegram after a pipeline step completes."""
    import os
    if not getattr(cfg, "telegram_step_updates", True):
        return
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        return
    lines = ["Quran Shorts — Step complete", "", f"Step: {step_name.replace('_', ' ').title()}"]
    if "count" in details:
        label = "Videos" if step_name == "render" else "Shorts"
        lines.append(f"{label}: {details['count']}")
    if "generated" in details and "total" in details:
        lines.append(f"Generated: {details['generated']}/{details['total']}")
    elif "total" in details:
        lines.append(f"Total: {details['total']}")
    if "approved" in details and "total" in details:
        lines.append(f"Approved: {details['approved']}/{details['total']}")
    lines.append("Status: OK")
    text = "\n".join(lines)
    try:
        from long_video.module2.telegram_client import TelegramBotClient
        client = TelegramBotClient(bot_token=bot_token)
        client.send_message(chat_id=chat_id, text=text)
        logger.info("Sent step update to Telegram: %s", step_name)
    except Exception as e:
        logger.warning("Telegram step update failed: %s", e)


def _send_text_chunks(client, chat_id: str, text: str, max_len: int = TELEGRAM_MESSAGE_MAX) -> None:
    """Send text to Telegram in chunks if longer than max_len."""
    while text:
        chunk = text[:max_len] if len(text) > max_len else text
        if len(text) > max_len:
            text = text[max_len:]
        else:
            text = ""
        if chunk.strip():
            client.send_message(chat_id=chat_id, text=chunk)


def _send_rendered_to_telegram(
    cfg: ShortsConfig,
    rendered_paths: list[Path],
    manifest_path: Path | None = None,
    log_if_skipped: bool = False,
) -> None:
    """Send rendered video files to Telegram with full voice script and full review."""
    import os
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        if log_if_skipped:
            logger.warning("Telegram not configured: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
        return
    shorts: dict = {}
    if manifest_path and manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            shorts = manifest.get("shorts", {}) or {}
        except Exception:
            pass
    try:
        from long_video.module2.telegram_client import TelegramBotClient
        client = TelegramBotClient(bot_token=bot_token)
        for path in rendered_paths:
            if not path.exists() or path.stat().st_size == 0:
                continue
            short_id = _short_id_from_path_stem(path.stem)
            short_data = shorts.get(short_id, {})

            # 1. Final voice script
            script_text = (short_data.get("narration_text") or "").strip()
            if script_text:
                script_message = "--- Final voice script ---\n\n" + script_text
                _send_text_chunks(client, chat_id, script_message)
                logger.info("Sent script to Telegram for %s", short_id)

            # 2. Final video with caption
            review_line = _load_review_score_line(cfg, short_id)
            caption = (
                _build_telegram_caption(short_data, path, review_score_line=review_line)
                if short_data
                else path.stem + (f"\n\n{review_line}" if review_line else "")
            )
            client.send_video(chat_id=chat_id, video_path=path, caption=caption)
            logger.info("Sent to Telegram: %s", path.name)

            # 3. Final review (full)
            review_text = _format_full_review_for_telegram(cfg, short_id)
            if review_text:
                _send_text_chunks(client, chat_id, review_text)
                logger.info("Sent full review to Telegram for %s", short_id)
    except Exception as e:
        logger.warning("Telegram send failed: %s", e)


def main() -> int:
    run_id = uuid.uuid4().hex[:8]
    setup_logging(
        app_name="shorts",
        run_id=run_id,
        initial_context={"run_id": run_id},
        max_bytes=10_000_000,
        backup_count=5,
    )
    try:
        return _main_impl(run_id)
    except Exception:
        logger.exception(
            "Shorts pipeline failed",
            extra={"run_id": run_id},
        )
        return 1


def _main_impl(run_id: str) -> int:
    args = _parse_args()
    if getattr(args, "from_scratch", False):
        args.reset_shorts = True
        args.full_pipeline = True
    cfg = _build_config(args)
    manifest_path = cfg.out_dir / "shorts_manifest.json"

    # Grok video generation default behavior:
    # - By default, run Grok in full-pipeline mode without requiring --grok-videos.
    # - Allow overriding via SHORTS_GROK_DEFAULT env:
    #     "false"/"0"/"no"/"off"/"disable"/"disabled" -> only run when --grok-videos is passed.
    grok_default_raw = os.getenv("SHORTS_GROK_DEFAULT", "").strip().lower()
    if grok_default_raw in ("false", "0", "no", "off", "disable", "disabled"):
        grok_default_enabled = False
    elif grok_default_raw in ("true", "1", "yes", "on", "enable", "enabled"):
        grok_default_enabled = True
    else:
        # No explicit override: default to enabled for full pipeline runs.
        grok_default_enabled = True

    if getattr(args, "send_telegram_only", False):
        first_id = _first_short_id(manifest_path)
        if not first_id:
            logger.error("No manifest or shorts; cannot send to Telegram.")
            return 1
        videos_dir = cfg.out_dir / "videos"
        video_path = get_latest_video_path(videos_dir, first_id)
        if not video_path or not video_path.exists() or video_path.stat().st_size == 0:
            logger.error("Rendered video not found for short: %s", first_id)
            return 1
        _send_rendered_to_telegram(cfg, [video_path], manifest_path=manifest_path, log_if_skipped=True)
        return 0

    while True:
        if args.reset_shorts:
            _reset_shorts_data(cfg)
            args.reset_shorts = False

        # When no pipeline flags passed, default to full pipeline
        no_pipeline_flags = not (
            args.generate_assets or args.render or args.full_pipeline
            or args.review or args.auto_improve or args.grok_videos
        )
        if no_pipeline_flags:
            args.full_pipeline = True

        do_scripts = True
        do_assets = args.generate_assets or args.full_pipeline
        do_render = args.render or args.full_pipeline
        do_review = args.review or args.auto_improve or cfg.review_enabled
        # Grok video generation:
        # - Always run when --grok-videos is explicitly set.
        # - Otherwise, when grok_default_enabled is True, run Grok as part of the
        #   standard full-pipeline flow.
        do_grok = args.grok_videos or (grok_default_enabled and args.full_pipeline)

        # If only a downstream stage is requested and manifest exists, skip script gen
        if (args.generate_assets or args.render or args.review or args.auto_improve or args.grok_videos) and not args.full_pipeline:
            if manifest_path.exists():
                do_scripts = False
            else:
                logger.error("No manifest found at %s. Run script generation first.", manifest_path)
                return 1

        if do_scripts:
            manifest_path = _run_scripts(cfg, args)
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                count = len(manifest.get("shorts", {}))
                _send_step_update(cfg, "scripts", {"count": count})
            except Exception:
                pass

        first_id = _first_short_id(manifest_path)
        short_ids = {first_id} if first_id else None
        if short_ids:
            set_log_context(short_id=first_id)
            logger.info("Processing one short: %s", first_id)

        # Telegram approval: visual plan gate then first-image gate (with optional Back loop)
        if cfg.telegram_approval_enabled and first_id:
            bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
            chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
            if not bot_token or not chat_id:
                logger.error(
                    "Telegram approval requires TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID. "
                    "Set them or omit --telegram-approval."
                )
                return 1
            from long_video.module2.telegram_client import TelegramBotClient
            from .telegram_approval import run_visual_plan_gate, run_first_image_gate
            from .asset_gen import apply_chosen_first_image, generate_assets_for_short

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            shorts = manifest.get("shorts", {})
            short_data = shorts.get(first_id, {})
            assets_dir = cfg.out_dir / "assets"
            short_dir = assets_dir / first_id
            state_path = cfg.out_dir / "telegram_approval_state.json"
            client = TelegramBotClient(bot_token=bot_token)
            telegram_approval_iteration = 0

            while True:
                telegram_approval_iteration += 1
                # Visual plan gate
                short_data = run_visual_plan_gate(
                    cfg=cfg,
                    short_id=first_id,
                    short_data=short_data,
                    manifest_path=manifest_path,
                    chat_id=chat_id,
                    state_path=state_path,
                    client=client,
                )
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["shorts"] = manifest.get("shorts", {})
                manifest["shorts"][first_id] = short_data
                manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

                if do_assets:
                    # After "Back" we need to regenerate first-image options with the new visual plan
                    gen, tot = _run_assets(
                        cfg, args, manifest_path, short_ids=short_ids,
                        force=(telegram_approval_iteration > 1),
                    )
                    _send_step_update(cfg, "assets", {"generated": gen, "total": tot})

                # Check if we have 3 option images (telegram first-image gate not yet done)
                meta_path = short_dir / "assets_meta.json"
                if not meta_path.exists():
                    break
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                image_paths = meta.get("image_paths", [])
                option_paths = [Path(p) for p in image_paths if Path(p).exists() and "option" in str(p)]
                if len(option_paths) < 2:
                    break

                # First-image gate
                choice = run_first_image_gate(
                    cfg=cfg,
                    short_id=first_id,
                    short_dir=short_dir,
                    image_option_paths=option_paths,
                    chat_id=chat_id,
                    state_path=state_path,
                    client=client,
                )
                if choice == "back":
                    logger.info("User chose BACK; returning to visual plan selection.")
                    continue
                apply_chosen_first_image(short_dir, choice, option_paths)
                break
        elif do_assets:
            gen, tot = _run_assets(cfg, args, manifest_path, short_ids=short_ids)
            _send_step_update(cfg, "assets", {"generated": gen, "total": tot})

        # After assets: if audio is too long, regenerate script/TTS; then set 8–10 Grok clips from actual audio.
        if (do_assets or do_scripts) and manifest_path.exists():
            _adjust_audio_and_visuals_based_on_duration(cfg, manifest_path, short_ids=short_ids)

        # Grok before render so the final MP4 uses Grok clips
        if do_grok:
            from .grok_video_gen import GrokModerationExhausted
            try:
                gen, tot = _run_grok_videos(cfg, args, manifest_path)
                _send_step_update(cfg, "grok_videos", {"generated": gen, "total": tot})
            except GrokModerationExhausted as e:
                logger.error("Pipeline stopped: %s", e)
                return 1

        # Pre-download background music so render can add it when select_track runs
        if do_render and manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                shorts = manifest.get("shorts", {})
                ids_to_render = short_ids if short_ids else set(shorts.keys())
                tones = {shorts[sid].get("emotional_tone", "calming") for sid in ids_to_render if sid in shorts}
                music_dir = cfg.out_dir / "music"
                from .music import ensure_track
                for tone in tones:
                    ensure_track(tone, music_dir)
            except Exception as e:
                logger.warning("Pre-download of background music failed (render will still run): %s", e)

        if do_render:
            rendered = _run_render(cfg, manifest_path, short_ids=short_ids)
            if rendered:
                _send_step_update(cfg, "render", {"count": len(rendered)})

        if do_review:
            approved, total = _run_review(cfg, manifest_path, auto_improve=args.auto_improve, short_ids=short_ids)
            _send_step_update(cfg, "review", {"approved": approved, "total": total})

        # Post-review: send full review + video + poll; wait for recreate vote (separate Telegram module)
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if chat_id and first_id and do_review:
            video_path = get_latest_video_path(cfg.out_dir / "videos", first_id)
            if video_path and video_path.exists() and video_path.stat().st_size > 0:
                from . import telegram_review

                poll_id = telegram_review.send_review_video_and_poll(cfg, first_id, video_path, chat_id=chat_id)
                if poll_id:
                    state_path = cfg.out_dir / "telegram_review_poll_state.json"
                    wait_s = getattr(cfg, "telegram_wait_seconds", 3600)
                    answer = telegram_review.wait_for_recreate_answer(
                        chat_id=chat_id,
                        poll_id=poll_id,
                        timeout_s=wait_s,
                        state_path=state_path,
                    )
                    if answer == "yes":
                        logger.info("User voted Yes: recreating from scratch.")
                        _reset_shorts_data(cfg)
                        continue
                    logger.info("User voted No or timeout: stopping.")

        break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
