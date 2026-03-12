"""Asset generation pipeline for shorts.

Reads shorts_manifest.json and produces per-short:
  - TTS audio (WAV) via Google Cloud Text-to-Speech
  - AI images (PNG, 9:16) via Vertex AI Imagen 3
  - assets_meta.json per short tracking files and actual audio duration
"""

from __future__ import annotations

import io
import json
import logging
import time
import wave
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import ShortsConfig

logger = logging.getLogger(__name__)


@dataclass
class ShortAssetsMeta:
    short_id: str
    audio_path: str | None = None
    audio_duration_s: float | None = None
    image_paths: list[str] = field(default_factory=list)
    visual_durations_s: list[float] = field(default_factory=list)
    status: str = "pending"
    errors: list[str] = field(default_factory=list)


def _wav_duration_seconds(wav_bytes: bytes) -> float:
    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
        frames = w.getnframes()
        rate = w.getframerate()
        return 0.0 if rate == 0 else frames / float(rate)


def _read_manifest(manifest_path: Path) -> dict[str, Any]:
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def _generate_audio(
    *,
    narration_text: str,
    out_path: Path,
    cfg: ShortsConfig,
) -> tuple[Path, float | None]:
    """Generate TTS audio and return (path, duration_seconds).
    If tts_tighten_to_target is True and duration exceeds target by >5%,
    re-synthesize once with a higher speaking_rate (capped at 1.2).
    """
    from long_video.module2.providers.google_tts import GoogleCloudTts

    tts = GoogleCloudTts()
    speaking_rate = cfg.tts_speaking_rate

    result = tts.synthesize(
        text=narration_text,
        out_path=out_path,
        language_code=cfg.language_code,
        voice_name=cfg.voice_name,
        sample_rate_hz=cfg.tts_sample_rate_hz,
        speaking_rate=speaking_rate,
    )
    duration = result.duration_s
    if duration is None and out_path.exists():
        duration = _wav_duration_seconds(out_path.read_bytes())

    if (
        duration is not None
        and getattr(cfg, "tts_tighten_to_target", True)
        # Only tighten when audio meaningfully exceeds the acceptable window
        and duration > getattr(cfg, "duration_max_s", cfg.duration_target_s)
    ):
        # Speed up speech relative to the target duration (shorten audio)
        new_rate = min(1.2, speaking_rate * duration / cfg.duration_target_s)
        if new_rate > speaking_rate:
            logger.info(
                "  TTS over target (%.1fs > %ds); re-generating with speaking_rate=%.2f",
                duration, cfg.duration_target_s, new_rate,
            )
            result = tts.synthesize(
                text=narration_text,
                out_path=out_path,
                language_code=cfg.language_code,
                voice_name=cfg.voice_name,
                sample_rate_hz=cfg.tts_sample_rate_hz,
                speaking_rate=new_rate,
            )
            duration = result.duration_s
            if duration is None and out_path.exists():
                duration = _wav_duration_seconds(out_path.read_bytes())

    return result.audio_path, duration


def regenerate_audio_for_short(
    *,
    short_id: str,
    narration_text: str,
    assets_dir: Path,
    cfg: ShortsConfig,
) -> tuple[Path, float | None]:
    """Regenerate TTS audio for a single short and return (path, duration_seconds)."""
    short_dir = assets_dir / short_id
    short_dir.mkdir(parents=True, exist_ok=True)
    audio_path = short_dir / "audio.wav"
    path, duration = _generate_audio(
        narration_text=narration_text,
        out_path=audio_path,
        cfg=cfg,
    )
    logger.info("  Regenerated audio for %s: %.1fs -> %s", short_id, duration or 0, path)
    return path, duration


_IMAGEN_RETRY_DELAYS = (5, 15, 30)
_IMAGEN_INTER_CALL_DELAY = 2.0

_IMAGEN_EMPTY_OR_SAFETY_HINT = (
    "  Hint: Imagen may have blocked this prompt (safety filter). "
    "Consider softening the visual description or checking safety_filter_level."
)

# Safety-specific retry configuration (in addition to transient/429 retries inside _generate_image)
_IMAGEN_SAFETY_MAX_ATTEMPTS = 5


def _is_imagen_empty_or_safety_error(exc: BaseException) -> bool:
    """True if the exception likely indicates empty/safety-filtered Imagen response."""
    msg = str(exc).lower()
    return (
        "no images" in msg
        or "safety" in msg
        or "empty result" in msg
        or "list index out of range" in msg
    )


def _apply_imagen_safety_suffix(prompt: str) -> str:
    """Append an explicit family-friendly safety clause to the Imagen prompt."""
    base = (prompt or "").strip()
    safety_suffix = (
        "family-friendly, avoid nudity, avoid sexual content, modest clothing, suitable for all ages."
    )
    if not base:
        return (
            "Cinematic 9:16 vertical illustration of the Quran verse in a gentle, reverent way. "
            + safety_suffix
        )
    lowered = base.lower()
    # Avoid duplicating if the caller already added similar language.
    if "avoid nudity" in lowered and "avoid sexual content" in lowered:
        return base
    if not base.endswith((".", "!", "?")):
        base = base + "."
    return f"{base} {safety_suffix}"


def _soften_visual_prompt(base_prompt: str, attempt: int) -> str:
    """Return a softened, safety-friendly variant of the visual prompt."""
    base = (base_prompt or "").strip()
    if not base:
        base = (
            "Cinematic 9:16 vertical illustration of the Quran verse in a gentle, "
            "family-friendly, reverent way."
        )

    safety_phrases = [
        "family-friendly, reverent Islamic imagery, peaceful atmosphere, no violence or gore, no sexual content, avoid nudity",
        "tasteful, soft lighting, gentle emotions, no graphic elements, modest clothing, suitable for all ages, avoid nudity",
        "simple, symbolic, worshipful focus on divine mercy and hope, no depictions of injury, blood, or sensuality, avoid nudity",
        "uplifting, calm, visually clean style, no controversial or disturbing details, respectful of all viewers, avoid nudity",
        "abstract or symbolic representation that avoids depicting bodies or faces in detail, yet clearly hopeful and reverent, avoid nudity",
    ]
    idx = max(0, min(len(safety_phrases) - 1, attempt - 1))
    safety = safety_phrases[idx]

    trimmed_base = base if len(base) <= 280 else base[:277] + "..."
    return f"{trimmed_base}. Style: {safety}."


def _try_generate_image_with_safety_retries(
    *,
    base_prompt: str,
    out_path: Path,
    cfg: ShortsConfig,
    short_id: str,
    image_label: str,
) -> tuple[Path | None, list[str]]:
    """Wrapper around _generate_image that handles safety-filter retries.

    Returns (image_path or None, error_messages).
    """
    errors: list[str] = []
    last_error: Exception | None = None
    current_prompt = base_prompt
    attempt_global = 0
    for attempt in range(1, _IMAGEN_SAFETY_MAX_ATTEMPTS + 1):
        attempt_global += 1
        try:
            result_path = _generate_image(
                prompt=current_prompt,
                out_path=out_path,
                cfg=cfg,
            )
            return result_path, errors
        except Exception as e:
            last_error = e
            msg = f"{image_label}_attempt_{attempt_global}: {e!r}"
            logger.error("  %s (attempt %d) failed: %s", image_label, attempt_global, e)
            if not _is_imagen_empty_or_safety_error(e):
                errors.append(msg)
                return None, errors

            errors.append(msg)
            logger.info(_IMAGEN_EMPTY_OR_SAFETY_HINT)

            if attempt < _IMAGEN_SAFETY_MAX_ATTEMPTS:
                current_prompt = _soften_visual_prompt(base_prompt, attempt_global + 1)
                time.sleep(_IMAGEN_INTER_CALL_DELAY)
                continue

    if last_error is not None and not errors:
        errors.append(f"{image_label}: {last_error!r}")
    return None, errors


def regenerate_images_for_short(
    *,
    short_id: str,
    short_data: dict[str, Any],
    assets_dir: Path,
    cfg: ShortsConfig,
) -> tuple[list[Path], list[float], list[str]]:
    """Regenerate Imagen images for a single short.

    Returns (image_paths, visual_durations_s, errors).
    """
    short_dir = assets_dir / short_id
    short_dir.mkdir(parents=True, exist_ok=True)

    visual_prompts = short_data.get("visual_prompts", []) or []
    if not visual_prompts:
        return [], [], [f"{short_id}: no visual_prompts to regenerate images from"]

    max_seg = getattr(cfg, "max_segment_duration_s", 6.0)
    continuous = cfg.continuous_visuals

    indices_to_generate = [0] if continuous else list(range(len(visual_prompts)))

    image_paths: list[Path] = []
    visual_durations: list[float] = []
    errors: list[str] = []

    for i in indices_to_generate:
        vp = visual_prompts[i]
        img_path = short_dir / f"img_{i}.png"
        prompt = vp.get("description", "")
        duration = min(float(vp.get("duration_s", 15)), max_seg)

        if img_path.exists():
            img_path.unlink()

        if i > 0:
            time.sleep(_IMAGEN_INTER_CALL_DELAY)

        label = f"image_{i}"
        result_path, img_errors = _try_generate_image_with_safety_retries(
            base_prompt=_apply_imagen_safety_suffix(prompt or ""),
            out_path=img_path,
            cfg=cfg,
            short_id=short_id,
            image_label=label,
        )
        if result_path is not None:
            image_paths.append(result_path)
            visual_durations.append(duration)
            logger.info("  Regenerated image %d for %s: %s", i, short_id, result_path)
        else:
            for err in img_errors:
                errors.append(err)

    if continuous and image_paths:
        for j in range(1, len(visual_prompts)):
            vp = visual_prompts[j]
            d = min(float(vp.get("duration_s", 15)), max_seg)
            visual_durations.append(d)

    return image_paths, visual_durations, errors


def _generate_image(
    *,
    prompt: str,
    out_path: Path,
    cfg: ShortsConfig,
) -> Path:
    """Generate a single image via Imagen with exponential backoff on 429."""
    from long_video.module2.providers.vertex_imagen import VertexImagen

    imagen = VertexImagen()
    last_exc: Exception | None = None

    for attempt in range(_len_retries := len(_IMAGEN_RETRY_DELAYS) + 1):
        try:
            result = imagen.generate_image_to_png(
                prompt=prompt,
                out_path=out_path,
                gcp_project=cfg.gcp_project,
                vertex_location=cfg.vertex_location,
                model=cfg.imagen_model,
                aspect_ratio=cfg.aspect_ratio,
                safety_filter_level=cfg.safety_filter_level,
                person_generation=cfg.person_generation,
            )
            return result.image_path
        except Exception as e:
            last_exc = e
            is_rate_limit = "429" in str(e) or "quota" in str(e).lower()
            if is_rate_limit and attempt < len(_IMAGEN_RETRY_DELAYS):
                delay = _IMAGEN_RETRY_DELAYS[attempt]
                logger.warning(
                    "Imagen rate-limited (attempt %d/%d). Retrying in %ds...",
                    attempt + 1, _len_retries, delay,
                )
                time.sleep(delay)
            else:
                raise

    raise last_exc  # type: ignore[misc]


def _is_cached(
    short_dir: Path,
    visual_prompt_count: int,
    skip_audio: bool,
    skip_images: bool,
    continuous_visuals: bool = False,
) -> bool:
    """Check if all expected assets already exist on disk."""
    meta_path = short_dir / "assets_meta.json"
    if not meta_path.exists():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False

    if meta.get("status") not in ("generated",):
        return False

    if not skip_audio:
        audio_path = meta.get("audio_path")
        if not audio_path or not Path(audio_path).exists():
            return False

    if not skip_images:
        existing = [p for p in meta.get("image_paths", []) if Path(p).exists()]
        # Telegram approval + continuous: we store 3 option paths until user picks; then 1 (img_0)
        telegram_options = continuous_visuals and meta.get("image_paths")
        if telegram_options and len(meta.get("image_paths", [])) == 3:
            required_images = 3  # options not yet selected
        else:
            required_images = 1 if continuous_visuals else visual_prompt_count
        if len(existing) < required_images:
            return False

    return True


def generate_assets_for_short(
    *,
    short_data: dict[str, Any],
    assets_dir: Path,
    cfg: ShortsConfig,
    skip_audio: bool = False,
    skip_images: bool = False,
    dry_run: bool = False,
    force: bool = False,
) -> ShortAssetsMeta:
    """Generate all assets for a single short."""
    short_id = short_data["short_id"]
    short_dir = assets_dir / short_id
    short_dir.mkdir(parents=True, exist_ok=True)

    visual_prompts = short_data.get("visual_prompts", [])

    if not force and not dry_run and _is_cached(
        short_dir, len(visual_prompts), skip_audio, skip_images, cfg.continuous_visuals
    ):
        logger.info("  Assets cached, skipping %s (use --force to regenerate)", short_id)
        meta_data = json.loads((short_dir / "assets_meta.json").read_text(encoding="utf-8"))
        return ShortAssetsMeta(**{
            k: v for k, v in meta_data.items()
            if k in ShortAssetsMeta.__dataclass_fields__
        })

    meta = ShortAssetsMeta(short_id=short_id)
    narration = short_data.get("narration_text", "")

    if dry_run:
        if not skip_audio:
            meta.audio_path = str(short_dir / "audio.wav")
        if not skip_images:
            max_seg = getattr(cfg, "max_segment_duration_s", 6.0)
            n_images = 1 if cfg.continuous_visuals else len(visual_prompts)
            for i in range(n_images):
                meta.image_paths.append(str(short_dir / f"img_{i}.png"))
            for vp in visual_prompts:
                d = float(vp.get("duration_s", 15))
                meta.visual_durations_s.append(min(d, max_seg))
        meta.status = "planned"
        _write_short_meta(short_dir, meta)
        return meta

    # --- Audio ---
    if not skip_audio and narration:
        audio_path = short_dir / "audio.wav"
        if not force and audio_path.exists():
            logger.info("  Audio cached: %s", audio_path)
            meta.audio_path = str(audio_path)
            meta.audio_duration_s = _wav_duration_seconds(audio_path.read_bytes())
        else:
            try:
                path, duration = _generate_audio(
                    narration_text=narration,
                    out_path=audio_path,
                    cfg=cfg,
                )
                meta.audio_path = str(path)
                meta.audio_duration_s = duration
                logger.info("  Audio: %.1fs -> %s", duration or 0, path)
            except Exception as e:
                meta.errors.append(f"audio: {e!r}")
                logger.error("  Audio failed: %s", e)

    # --- Images ---
    if not skip_images and visual_prompts:
        max_seg = getattr(cfg, "max_segment_duration_s", 6.0)
        continuous = cfg.continuous_visuals
        telegram_first_options = getattr(cfg, "telegram_approval_enabled", False) and continuous

        if telegram_first_options:
            # Generate 2-3 first-image options for Telegram gate; do not write img_0.png yet
            from .telegram_approval import get_first_image_option_prompts

            option_prompts = get_first_image_option_prompts(cfg, short_data, count=3)
            for idx, prompt in enumerate(option_prompts):
                opt_path = short_dir / f"img_0_option{idx + 1}.png"
                label = f"first_image_option_{idx + 1}"
                if not force and opt_path.exists():
                    meta.image_paths.append(str(opt_path))
                    logger.info("  First-image option %d cached: %s", idx + 1, opt_path.name)
                    continue
                if idx > 0:
                    time.sleep(_IMAGEN_INTER_CALL_DELAY)

                img_path, img_errors = _try_generate_image_with_safety_retries(
                    base_prompt=_apply_imagen_safety_suffix(prompt or ""),
                    out_path=opt_path,
                    cfg=cfg,
                    short_id=short_id,
                    image_label=label,
                )
                if img_path is not None:
                    meta.image_paths.append(str(img_path))
                    logger.info("  First-image option %d: %s", idx + 1, img_path)
                else:
                    for err in img_errors:
                        meta.errors.append(err)
            for vp in visual_prompts:
                d = min(float(vp.get("duration_s", 15)), max_seg)
                meta.visual_durations_s.append(d)
        else:
            # In continuous mode we generate only the first image; durations for all N clips
            indices_to_generate = [0] if continuous else list(range(len(visual_prompts)))
            for i in indices_to_generate:
                vp = visual_prompts[i]
                img_path = short_dir / f"img_{i}.png"
                prompt = vp.get("description", "")
                duration = min(float(vp.get("duration_s", 15)), max_seg)

                if not force and img_path.exists():
                    logger.info("  Image %d cached: %s", i, img_path)
                    meta.image_paths.append(str(img_path))
                    meta.visual_durations_s.append(duration)
                    continue

                if i > 0:
                    time.sleep(_IMAGEN_INTER_CALL_DELAY)

                label = f"image_{i}"
                result_path, img_errors = _try_generate_image_with_safety_retries(
                    base_prompt=_apply_imagen_safety_suffix(prompt or ""),
                    out_path=img_path,
                    cfg=cfg,
                    short_id=short_id,
                    image_label=label,
                )
                if result_path is not None:
                    meta.image_paths.append(str(result_path))
                    meta.visual_durations_s.append(duration)
                    logger.info("  Image %d: %s", i, result_path)
                else:
                    for err in img_errors:
                        meta.errors.append(err)
            # Continuous mode: one image only; ensure we have N durations for Grok/render
            if continuous:
                for j in range(1, len(visual_prompts)):
                    d = min(float(visual_prompts[j].get("duration_s", 15)), max_seg)
                    meta.visual_durations_s.append(d)

    meta.status = "generated" if not meta.errors else "partial"
    _write_short_meta(short_dir, meta)
    return meta


def _write_short_meta(short_dir: Path, meta: ShortAssetsMeta) -> None:
    path = short_dir / "assets_meta.json"
    path.write_text(
        json.dumps(asdict(meta), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def apply_chosen_first_image(
    short_dir: Path,
    chosen_index: int,
    option_paths: list[Path],
) -> None:
    """Copy chosen option to img_0.png and update assets_meta.json to list only img_0."""
    from .telegram_approval import set_chosen_first_image
    set_chosen_first_image(short_dir, chosen_index, option_paths)
    meta_path = short_dir / "assets_meta.json"
    if not meta_path.exists():
        return
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    img_0_path = short_dir / "img_0.png"
    meta["image_paths"] = [str(img_0_path)]
    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def run_asset_generation(
    *,
    cfg: ShortsConfig,
    manifest_path: Path | None = None,
    short_ids: set[str] | None = None,
    skip_audio: bool = False,
    skip_images: bool = False,
    dry_run: bool = False,
    force: bool = False,
) -> list[ShortAssetsMeta]:
    """Generate assets for all (or selected) shorts in the manifest."""
    mpath = manifest_path or (cfg.out_dir / "shorts_manifest.json")
    manifest = _read_manifest(mpath)
    shorts = manifest.get("shorts", {})

    if short_ids:
        shorts = {k: v for k, v in shorts.items() if k in short_ids}

    assets_dir = cfg.out_dir / "assets"
    results: list[ShortAssetsMeta] = []

    for i, (sid, short_data) in enumerate(shorts.items(), 1):
        logger.info("[%d/%d] Generating assets for %s", i, len(shorts), sid)
        meta = generate_assets_for_short(
            short_data=short_data,
            assets_dir=assets_dir,
            cfg=cfg,
            skip_audio=skip_audio,
            skip_images=skip_images,
            dry_run=dry_run,
            force=force,
        )
        results.append(meta)

    summary_path = assets_dir / "generation_summary.json"
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(results),
        "generated": sum(1 for r in results if r.status == "generated"),
        "partial": sum(1 for r in results if r.status == "partial"),
        "planned": sum(1 for r in results if r.status == "planned"),
        "shorts": {r.short_id: asdict(r) for r in results},
    }
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("Asset generation complete. Summary: %s", summary_path)
    return results
