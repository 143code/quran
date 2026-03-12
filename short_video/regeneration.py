from __future__ import annotations

import json
import logging
from dataclasses import asdict as dc_asdict
from pathlib import Path
from typing import Any

from .config import ShortsConfig
from .intake import load_shorts_inputs
from .output import _estimate_caption_segments
from .script_gen import generate_short
from .asset_gen import regenerate_audio_for_short, regenerate_images_for_short

logger = logging.getLogger(__name__)


def _read_manifest(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def regenerate_short_for_grok(
    *,
    short_id: str,
    cfg: ShortsConfig,
    manifest_path: Path,
) -> dict[str, Any]:
    """Regenerate script, audio, captions, and images for a short after Grok moderation.

    This is intended to be called from the Grok pipeline when a clip is persistently
    moderated. It:
      - Regenerates the script with LLM enabled
      - Updates shorts_manifest.json for this short
      - Regenerates TTS audio and updates assets_meta.json
      - Regenerates Imagen image(s) and updates assets_meta.json
    Returns the updated short_data dict.
    """
    if not manifest_path.exists():
        raise RuntimeError(f"Manifest not found for Grok regeneration: {manifest_path}")

    manifest = _read_manifest(manifest_path)
    shorts: dict[str, Any] = manifest.get("shorts", {}) or {}
    if short_id not in shorts:
        raise KeyError(f"Short id {short_id!r} not found in manifest for Grok regeneration")

    # Load inputs and find the corresponding ShortsInput.
    inputs = load_shorts_inputs(cfg.input_path, cfg.format_types)
    inputs_by_id = {inp.input_id: inp for inp in inputs}
    inp = inputs_by_id.get(short_id)
    if inp is None:
        logger.warning("Cannot regenerate short %s for Grok: no ShortsInput found", short_id)
        return shorts[short_id]

    # Regenerate script with LLM enabled explicitly.
    logger.info("Regenerating script for %s to handle Grok moderation", short_id)
    new_script = generate_short(inp, cfg, use_llm=True)
    new_short_data = dc_asdict(new_script)
    shorts[short_id] = new_short_data

    # Regenerate audio.
    assets_dir = cfg.out_dir / "assets"
    audio_path, new_duration = regenerate_audio_for_short(
        short_id=short_id,
        narration_text=new_script.narration_text,
        assets_dir=assets_dir,
        cfg=cfg,
    )

    # Update or create assets_meta.json for this short.
    short_dir = assets_dir / short_id
    short_dir.mkdir(parents=True, exist_ok=True)
    meta_path = short_dir / "assets_meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    else:
        meta = {}

    meta.update(
        {
            "short_id": short_id,
            "audio_path": str(audio_path),
            "audio_duration_s": new_duration,
        }
    )

    # Recompute caption segments using the new narration and actual duration.
    effective_duration = int(round(new_duration or cfg.duration_target_s))
    captions = _estimate_caption_segments(new_script.narration_text, effective_duration)
    new_short_data["caption_segments"] = [dc_asdict(c) for c in captions]

    # Regenerate images based on the updated visual_prompts.
    image_paths, visual_durs, img_errors = regenerate_images_for_short(
        short_id=short_id,
        short_data=new_short_data,
        assets_dir=assets_dir,
        cfg=cfg,
    )
    meta["image_paths"] = [str(p) for p in image_paths]
    meta["visual_durations_s"] = visual_durs

    errors = list(meta.get("errors", []))
    if img_errors:
        errors.extend(img_errors)
    meta["errors"] = errors
    meta["status"] = "generated" if not errors else "partial"

    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    manifest["shorts"] = shorts
    _write_manifest(manifest_path, manifest)

    return new_short_data


def regenerate_first_image_for_short(
    *,
    short_id: str,
    cfg: ShortsConfig,
    manifest_path: Path,
) -> Path | None:
    """Regenerate only the first Imagen image (img_0.png) for a short.

    This is used by the Grok pipeline to try a new first image without changing
    narration or the script. It refreshes assets_meta.json with the new image
    paths and visual durations and returns the new img_0.png path, or None on
    failure.
    """
    if not manifest_path.exists():
        raise RuntimeError(f"Manifest not found for first-image regeneration: {manifest_path}")

    manifest = _read_manifest(manifest_path)
    shorts: dict[str, Any] = manifest.get("shorts", {}) or {}
    short_data = shorts.get(short_id)
    if not short_data:
        raise KeyError(f"Short id {short_id!r} not found in manifest for first-image regeneration")

    assets_dir = cfg.out_dir / "assets"
    image_paths, visual_durs, img_errors = regenerate_images_for_short(
        short_id=short_id,
        short_data=short_data,
        assets_dir=assets_dir,
        cfg=cfg,
    )

    short_dir = assets_dir / short_id
    short_dir.mkdir(parents=True, exist_ok=True)
    meta_path = short_dir / "assets_meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    else:
        meta = {}

    # Preserve existing audio fields if present, only update image-related fields.
    meta.setdefault("short_id", short_id)
    meta["image_paths"] = [str(p) for p in image_paths]
    meta["visual_durations_s"] = visual_durs

    errors = list(meta.get("errors", []))
    if img_errors:
        errors.extend(img_errors)
    meta["errors"] = errors
    meta["status"] = "generated" if not errors else "partial"

    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if not image_paths:
        return None
    return image_paths[0]

