from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

FORMAT_TYPES = ("verse_of_day", "did_you_know", "character_profile", "modern_application")
VOICE_STYLES = ("calming", "authoritative", "dramatic")
LLM_PROVIDERS = ("gemini", "openai", "none")


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv  # type: ignore

        root = Path(__file__).resolve().parents[1]
        env_file = root / ".env"
        if env_file.exists():
            load_dotenv(env_file, override=False)
    except ImportError:
        pass


_load_dotenv()


@dataclass(frozen=True)
class ShortsConfig:
    project_root: Path
    input_path: Path
    out_dir: Path

    format_types: tuple[str, ...] = FORMAT_TYPES

    # LLM settings
    llm_provider: str = "gemini"
    llm_model: str = "gemini-2.0-flash-001"

    # Short parameters
    duration_target_s: int = 45
    # Maximum acceptable audio duration before full script/TTS regeneration
    duration_max_s: int = 60
    voice_style: str = "calming"
    aspect_ratio: str = "9:16"
    cta_default: str = "Subscribe for daily Quran."

    # Google Cloud
    gcp_project: str | None = None
    vertex_location: str = "us-central1"

    # TTS (Google Cloud Text-to-Speech)
    language_code: str = "en-US"
    voice_name: str | None = "en-US-Casual-K"
    tts_speaking_rate: float = 0.75  # meditative pace (1.0 = normal)
    tts_tighten_to_target: bool = True  # re-gen TTS with higher rate if over target duration
    tts_sample_rate_hz: int = 24000

    # Imagen (Vertex AI — always 9:16 for shorts)
    imagen_model: str = "imagen-3.0-generate-002"
    safety_filter_level: str = "block_some"
    person_generation: str = "allow_adult"

    # Render settings
    output_width: int = 1080
    output_height: int = 1920
    fps: int = 24
    transition_duration_s: float = 0.5
    crossfade_duration_s: float = 0.3
    captions_enabled: bool = False
    caption_font_size: int = 60
    render_threads: int = 4
    render_preset: str = "fast"

    # Background music
    bg_music_path: str | None = None
    bg_music_volume: float = 0.2
    bg_music_dir: Path | None = None

    # Ken Burns effect
    ken_burns_enabled: bool = True
    ken_burns_zoom: float = 1.08

    # Review agent settings
    review_enabled: bool = True
    quality_threshold: int = 8
    max_review_iterations: int = 5

    # Continuous visuals: only first image generated; subsequent clips from last frame of previous
    continuous_visuals: bool = True

    # Telegram approval (hard gate: wait for user reply before continuing)
    telegram_approval_enabled: bool = False
    telegram_wait_seconds: int = 3600  # 1 hour for poll / approval waits
    telegram_step_updates: bool = True  # send status message after each pipeline step

    # Branded outro (signature clip appended after main short)
    outro_enabled: bool = True
    outro_path: Path | None = None
    outro_crossfade_s: float = 0.3

    # Grok video generation (browser automation)
    grok_clip_duration_s: int = 6
    grok_browser_profile: Path | None = None
    grok_timeout_per_video_s: int = 300
    grok_headless: bool = False
    grok_telegram_moderation_enabled: bool = True
    grok_moderation_max_rounds: int = 3

    # Strict cap: no segment longer than this (Grok outputs ~6s clips)
    max_segment_duration_s: float = 6.0

    # Clip speed scaling to match segment duration (Part 2)
    clip_speed_match_enabled: bool = True
    clip_speed_factor_min: float = 0.90  # never slow Grok below 0.90x to avoid blur
    clip_speed_factor_max: float = 2.0

    # Grok watermark removal (FFmpeg delogo when loading Grok clips in render)
    grok_watermark_remove: bool = True
    # (x, y, w, h) for delogo; None = auto bottom-right from frame size
    grok_watermark_region: tuple[int, int, int, int] | None = None

    # Grok strictness: require Grok clips before render and cap attempts
    strict_grok_required: bool = True
    max_grok_attempts_per_clip: int = 10


def default_config(project_root: Path | None = None) -> ShortsConfig:
    root = project_root or Path(__file__).resolve().parents[1]
    # Default outro location: short_video/assets/shorts_end.mp4 (can be overridden by env / CLI)
    default_outro = root / "short_video" / "assets" / "shorts_end.mp4"
    outro_env = os.getenv("SHORTS_OUTRO_PATH", "").strip()
    if outro_env:
        outro_path: Path | None = Path(outro_env)
    elif default_outro.exists() and default_outro.stat().st_size > 0:
        outro_path = default_outro
    else:
        outro_path = None

    return ShortsConfig(
        project_root=root,
        input_path=root / "output" / "segments.json",
        out_dir=root / "output" / "shorts",
        llm_provider=os.getenv("SHORTS_LLM_PROVIDER", "gemini"),
        llm_model=os.getenv("SHORTS_LLM_MODEL", "gemini-2.0-flash-001"),
        duration_target_s=int(os.getenv("SHORTS_DURATION_S", "45")),
        duration_max_s=int(os.getenv("SHORTS_DURATION_MAX_S", "60")),
        voice_style=os.getenv("SHORTS_VOICE_STYLE", "calming"),
        cta_default=os.getenv("SHORTS_CTA", "Subscribe for daily Quran."),
        gcp_project=os.getenv("GOOGLE_CLOUD_PROJECT"),
        vertex_location=os.getenv("VERTEX_LOCATION", "us-central1"),
        language_code=os.getenv("TTS_LANGUAGE_CODE", "en-US"),
        voice_name=os.getenv("TTS_VOICE_NAME", "en-US-Casual-K"),
        tts_speaking_rate=float(os.getenv("TTS_SPEAKING_RATE", "0.75")),
        continuous_visuals=os.getenv("SHORTS_CONTINUOUS_VISUALS", "true").lower() not in ("false", "0", "no"),
        review_enabled=os.getenv("SHORTS_REVIEW_ENABLED", "true").lower() not in ("false", "0", "no"),
        telegram_approval_enabled=os.getenv("SHORTS_TELEGRAM_APPROVAL", "false").lower() in ("true", "1", "yes"),
        telegram_wait_seconds=int(os.getenv("SHORTS_TELEGRAM_WAIT_SECONDS", "3600")),
        telegram_step_updates=os.getenv("SHORTS_TELEGRAM_STEP_UPDATES", "true").lower() not in ("false", "0", "no"),
        outro_enabled=os.getenv("SHORTS_OUTRO_ENABLED", "true").lower() not in ("false", "0", "no") or outro_path is not None,
        outro_path=outro_path,
        outro_crossfade_s=float(os.getenv("SHORTS_OUTRO_CROSSFADE_S", "0.3")),
        grok_browser_profile=Path(os.environ.get("LOCALAPPDATA", os.environ.get("TEMP", str(root)))) / "quran_grok_profile",
        max_segment_duration_s=float(os.getenv("SHORTS_MAX_SEGMENT_DURATION_S", "6")),
        clip_speed_match_enabled=os.getenv("SHORTS_CLIP_SPEED_MATCH", "true").lower() in ("true", "1", "yes"),
        clip_speed_factor_min=float(os.getenv("SHORTS_CLIP_SPEED_FACTOR_MIN", "0.90")),
        clip_speed_factor_max=float(os.getenv("SHORTS_CLIP_SPEED_FACTOR_MAX", "2.0")),
        grok_watermark_remove=os.getenv("SHORTS_GROK_WATERMARK_REMOVE", "true").lower() not in ("false", "0", "no"),
        grok_watermark_region=None,  # None = auto bottom-right; or set from env "x,y,w,h"
        grok_telegram_moderation_enabled=os.getenv("SHORTS_GROK_TELEGRAM_MODERATION", "true").lower() not in ("false", "0", "no"),
        grok_moderation_max_rounds=int(os.getenv("SHORTS_GROK_MODERATION_MAX_ROUNDS", "3")),
        strict_grok_required=os.getenv("SHORTS_GROK_STRICT", "true").lower() not in ("false", "0", "no", "off", "disabled"),
        max_grok_attempts_per_clip=int(os.getenv("SHORTS_GROK_MAX_ATTEMPTS", "10")),
    )
