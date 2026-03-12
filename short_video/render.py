"""Video render pipeline for shorts.

Composes a final 9:16 MP4 from:
  - TTS audio (WAV)
  - AI-generated images (PNG sequence) with Ken Burns zoom/pan
  - Animated pop-up captions at phrase boundaries
  - Optional background music layer
Uses MoviePy for composition.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from moviepy.video.fx.CrossFadeIn import CrossFadeIn
from moviepy.video.fx.CrossFadeOut import CrossFadeOut
from moviepy.video.fx.MultiplySpeed import MultiplySpeed

from .config import ShortsConfig
from .video_utils import (
    default_watermark_region,
    get_video_dimensions,
    remove_watermark_ffmpeg,
)

logger = logging.getLogger(__name__)


def _create_minimal_outro(path: Path, width: int, height: int, duration_s: float = 5.0) -> None:
    """Create a minimal black 9:16 video as placeholder when shorts_end.mp4 is missing."""
    try:
        from moviepy import ColorClip

        path.parent.mkdir(parents=True, exist_ok=True)
        clip = ColorClip(size=(width, height), color=(0, 0, 0), duration=duration_s)
        clip.write_videofile(
            str(path),
            fps=24,
            codec="libx264",
            audio=False,
            logger=None,
        )
        clip.close()
        logger.info("  Created minimal outro placeholder: %s", path)
    except Exception as e:
        logger.warning("Failed to create outro placeholder %s: %s", path, e)


def _find_bold_font() -> str:
    """Resolve a bold font path that works on both Windows and Linux."""
    win_dir = os.environ.get("WINDIR", r"C:\Windows")
    candidates = [
        os.path.join(win_dir, "Fonts", "arialbd.ttf"),
        os.path.join(win_dir, "Fonts", "arial.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return "Arial"


def _load_assets_meta(assets_dir: Path, short_id: str) -> dict[str, Any] | None:
    meta_path = assets_dir / short_id / "assets_meta.json"
    if not meta_path.exists():
        return None
    return json.loads(meta_path.read_text(encoding="utf-8"))


def _scale_timings(
    original_durations: list[float],
    actual_total: float,
) -> list[float]:
    """Scale visual durations proportionally to match actual audio length."""
    total_orig = sum(original_durations)
    if total_orig <= 0:
        count = len(original_durations)
        return [actual_total / count] * count if count else []
    ratio = actual_total / total_orig
    return [d * ratio for d in original_durations]


def _clamp_and_redistribute_durations(
    scaled_durations: list[float],
    required_sum: float,
    max_segment_s: float,
) -> list[float]:
    """Clamp each duration at max_segment_s; redistribute shortfall to segments under cap."""
    clamped = [min(d, max_segment_s) for d in scaled_durations]
    shortfall = required_sum - sum(clamped)
    if shortfall <= 0:
        return clamped
    headroom = [max(0.0, max_segment_s - clamped[i]) for i in range(len(clamped))]
    total_headroom = sum(headroom)
    if total_headroom <= 0:
        return clamped
    result = list(clamped)
    for i in range(len(result)):
        if headroom[i] > 0 and shortfall > 0:
            add = shortfall * (headroom[i] / total_headroom)
            result[i] = min(clamped[i] + add, max_segment_s)
    return result


def _scale_caption_segments(
    captions: list[dict[str, Any]],
    target_duration_s: int,
    actual_duration: float,
) -> list[dict[str, Any]]:
    """Scale caption start/end times to match actual audio duration."""
    if target_duration_s <= 0:
        return captions
    ratio = actual_duration / target_duration_s
    return [
        {
            "text": c["text"],
            "start_s": c["start_s"] * ratio,
            "end_s": min(c["end_s"] * ratio, actual_duration),
        }
        for c in captions
    ]


def _seconds_to_srt_time(s: float) -> str:
    """Format seconds as SRT timestamp HH:MM:SS,mmm."""
    s = max(0.0, s)
    h = int(s // 3600)
    s = s % 3600
    m = int(s // 60)
    s = s % 60
    sec = int(s)
    ms = min(999, int(round((s - sec) * 1000)))
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def _write_srt(captions: list[dict[str, Any]], path: Path) -> None:
    """Write caption segments to an SRT file (same timings as burned-in captions)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for i, cap in enumerate(captions, 1):
        start_s = cap["start_s"]
        end_s = cap["end_s"]
        if end_s <= start_s:
            continue
        lines.append(str(i))
        lines.append(f"{_seconds_to_srt_time(start_s)} --> {_seconds_to_srt_time(end_s)}")
        lines.append(cap["text"].replace("\n", " ").strip())
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _make_ken_burns_clip(
    img_path: str,
    width: int,
    height: int,
    duration: float,
    zoom: float,
    idx: int,
) -> Any:
    """Create an image clip with a visible Ken Burns zoom/pan effect.

    Loads the image oversized (width*zoom x height*zoom), then crops a
    (width x height) window that slowly moves across the frame.
    Even-indexed clips zoom in, odd-indexed zoom out.
    """
    from moviepy import ImageClip

    if zoom <= 1.0 or duration <= 0:
        return ImageClip(img_path).resized((width, height)).with_duration(duration)

    ow = int(width * zoom)
    oh = int(height * zoom)
    base = ImageClip(img_path).resized((ow, oh)).with_duration(duration)

    max_dx = ow - width
    max_dy = oh - height

    def crop_frame(get_frame: Any, t: float) -> Any:
        progress = t / duration if duration > 0 else 0
        if idx % 2 == 0:
            frac = progress
        else:
            frac = 1.0 - progress
        cx = int(max_dx * frac / 2)
        cy = int(max_dy * frac / 2)
        frame = get_frame(t)
        return frame[cy: cy + height, cx: cx + width]

    cropped = base.transform(crop_frame)
    return cropped.with_duration(duration)


def render_short(
    *,
    short_data: dict[str, Any],
    assets_dir: Path,
    videos_dir: Path,
    cfg: ShortsConfig,
) -> Path | None:
    """Render a single short to MP4. Returns the output path or None on failure."""
    try:
        from moviepy import (
            AudioFileClip,
            CompositeAudioClip,
            CompositeVideoClip,
            ImageClip,
            TextClip,
            VideoFileClip,
            concatenate_videoclips,
        )
    except ImportError:
        logger.error("moviepy is not installed. Run: pip install moviepy")
        raise

    short_id = short_data["short_id"]
    meta = _load_assets_meta(assets_dir, short_id)
    if not meta:
        logger.error("No assets_meta.json found for %s", short_id)
        return None

    audio_path = meta.get("audio_path")
    image_paths = meta.get("image_paths", [])

    if not audio_path or not Path(audio_path).exists():
        logger.error("Audio file missing for %s: %s", short_id, audio_path)
        return None
    if not image_paths:
        logger.error("No images found for %s", short_id)
        return None

    existing_images = [p for p in image_paths if Path(p).exists()]
    if not existing_images:
        logger.error("All image files missing for %s", short_id)
        return None

    width, height = cfg.output_width, cfg.output_height

    audio_clip = AudioFileClip(audio_path)
    actual_duration = audio_clip.duration

    grok_dir = cfg.out_dir / "grok_videos" / short_id
    grok_video_count = 0
    grok_meta_path = grok_dir / "grok_meta.json"
    grok_meta: dict[str, Any] | None = None
    if grok_dir.exists():
        grok_video_count = sum(
            1 for p in grok_dir.glob("video_*.mp4")
            if p.stat().st_size > 1000
        )
        if grok_meta_path.exists():
            try:
                grok_meta = json.loads(grok_meta_path.read_text(encoding="utf-8"))
            except Exception:
                grok_meta = None

    planned_clips = len(short_data.get("visual_prompts", []))

    # Strict Grok mode: require full set of valid Grok clips when visuals are planned.
    if getattr(cfg, "strict_grok_required", False) and planned_clips > 0:
        if not grok_dir.exists() or not grok_meta_path.exists():
            logger.error(
                "Strict Grok mode: Grok metadata missing for %s (expected %d clips).",
                short_id,
                planned_clips,
            )
            raise RuntimeError(f"Strict Grok mode: missing grok_meta.json for {short_id}")
        valid_clips = [
            p for p in grok_dir.glob("video_*.mp4")
            if p.stat().st_size > 1000
        ]
        if len(valid_clips) < planned_clips:
            logger.error(
                "Strict Grok mode: expected %d valid clips for %s, found %d.",
                planned_clips,
                short_id,
                len(valid_clips),
            )
            raise RuntimeError(
                f"Strict Grok mode: insufficient Grok clips for {short_id} "
                f"(expected {planned_clips}, found {len(valid_clips)})"
            )

    visual_durations_orig = meta.get("visual_durations_s", [])
    if grok_video_count > 0:
        n_clips = grok_video_count
        if len(visual_durations_orig) != n_clips:
            per_clip = actual_duration / n_clips
            visual_durations_orig = [per_clip] * n_clips
    else:
        if len(visual_durations_orig) != len(existing_images):
            per_image = actual_duration / len(existing_images)
            visual_durations_orig = [per_image] * len(existing_images)
        n_clips = len(existing_images)

    if grok_video_count == 0 and planned_clips > 0 and not getattr(cfg, "strict_grok_required", False):
        logger.warning(
            "Grok: no usable clips found for %s (planned=%d); falling back to still image(s) only.",
            short_id,
            planned_clips,
        )
    elif 0 < grok_video_count < planned_clips and not getattr(cfg, "strict_grok_required", False):
        logger.warning(
            "Grok: partial clips for %s (planned=%d, available=%d). Rendering with available clips + image fallback.",
            short_id,
            planned_clips,
            grok_video_count,
        )
    elif grok_video_count == 1 and planned_clips > 1 and not getattr(cfg, "strict_grok_required", False):
        logger.warning(
            "Grok: only 1 clip available for %s but %d prompts planned; this will appear as a single long visual.",
            short_id,
            planned_clips,
        )

    if grok_meta:
        videos_meta = grok_meta.get("videos", []) or []
        counts_by_status: dict[str, int] = {}
        for v in videos_meta:
            st = v.get("status", "unknown")
            counts_by_status[st] = counts_by_status.get(st, 0) + 1
        if counts_by_status:
            logger.info(
                "Grok meta for %s: %s",
                short_id,
                ", ".join(f"{k}={v}" for k, v in sorted(counts_by_status.items())),
            )
    crossfade_s = getattr(cfg, "crossfade_duration_s", 0.3)
    max_crossfade = actual_duration / n_clips * 0.5
    use_crossfade = n_clips > 1 and crossfade_s > 0 and crossfade_s <= max_crossfade
    if use_crossfade:
        crossfade_s = min(crossfade_s, max_crossfade)

    if use_crossfade:
        clip_dur = (actual_duration + (n_clips - 1) * crossfade_s) / n_clips
        scaled_durations = [clip_dur] * n_clips
    else:
        scaled_durations = _scale_timings(visual_durations_orig, actual_duration)

    max_seg = getattr(cfg, "max_segment_duration_s", 6.0)
    # For Grok-based flows (grok_video_count > 0), we want to freely scale clip
    # durations to fill the full audio length. Do not clamp to max_seg there,
    # otherwise the visual timeline can end far earlier than the narration.
    if max_seg > 0 and scaled_durations and grok_video_count == 0:
        if use_crossfade:
            required_sum = actual_duration + (n_clips - 1) * crossfade_s
        else:
            transition_pre = min(cfg.transition_duration_s, min(scaled_durations) / 2)
            required_sum = actual_duration + (n_clips - 1) * transition_pre
        scaled_durations = _clamp_and_redistribute_durations(
            scaled_durations, required_sum, max_seg
        )

    # Warn when narration is much longer than Grok visuals (would require speed < min factor)
    min_speed = getattr(cfg, "clip_speed_factor_min", 0.90)
    if grok_video_count > 0 and min_speed > 0:
        visual_total = 0.0
        for j in range(grok_video_count):
            p = grok_dir / f"video_{j}.mp4"
            if p.exists() and p.stat().st_size > 1000:
                try:
                    v = VideoFileClip(str(p))
                    visual_total += v.duration
                    v.close()
                except Exception:
                    pass
        if visual_total > 0:
            ratio = actual_duration / visual_total
            if ratio > (1.0 / min_speed) + 0.01:
                logger.warning(
                    "Narration is much longer than visuals for %s: would require Grok speed < %.2fx. "
                    "Playing Grok at native speed and filling remaining time; consider regenerating a shorter narrative.",
                    short_id,
                    min_speed,
                )

    # For fallback (Ken Burns/static): use first image when we have fewer images than clips (e.g. continuous)
    def _fallback_image_path(index: int) -> str:
        return existing_images[min(index, len(existing_images) - 1)]

    # Track Grok clips loaded from watermark-removed temp files for cleanup
    _grok_raw_clips_and_temps: list[tuple[Any, Path]] = []

    visual_clips = []
    for i in range(n_clips):
        dur = scaled_durations[i]
        img_path = _fallback_image_path(i)
        grok_clip_path = grok_dir / f"video_{i}.mp4"

        if grok_clip_path.exists() and grok_clip_path.stat().st_size > 1000:
            load_path: Path = grok_clip_path
            if getattr(cfg, "grok_watermark_remove", False):
                dims = get_video_dimensions(grok_clip_path)
                if dims:
                    w, h = dims
                    region = getattr(cfg, "grok_watermark_region", None) or default_watermark_region(w, h)
                    cleaned = remove_watermark_ffmpeg(grok_clip_path, region, output_path=None)
                    if cleaned is not None:
                        load_path = cleaned
                    else:
                        logger.warning("  Clip %d: watermark removal failed, using original", i)
                else:
                    logger.warning("  Clip %d: could not get dimensions for delogo, using original", i)
            raw = VideoFileClip(str(load_path))
            if load_path != grok_clip_path:
                _grok_raw_clips_and_temps.append((raw, load_path))
            trim_end = min(dur, raw.duration)
            clip = raw.resized((width, height)).subclipped(0, trim_end)
            # Optionally speed-scale to match dur; else do not extend past raw.duration (use fill).
            factor = clip.duration / dur if dur > 0 else 1.0
            speed_ok = (
                getattr(cfg, "clip_speed_match_enabled", True)
                and getattr(cfg, "clip_speed_factor_min", 0.90) <= factor <= getattr(cfg, "clip_speed_factor_max", 2.0)
            )
            if speed_ok:
                clip = clip.with_effects([MultiplySpeed(final_duration=dur)])
                logger.info("  Clip %d: Grok video speed %.2fx -> %.1fs", i, factor, dur)
            elif clip.duration < dur and (dur - clip.duration) > 0.05:
                fill_dur = dur - clip.duration
                grok_dur = clip.duration
                if cfg.ken_burns_enabled:
                    fill_clip = _make_ken_burns_clip(
                        img_path, width, height, fill_dur, cfg.ken_burns_zoom, i
                    )
                else:
                    fill_clip = ImageClip(img_path).resized((width, height)).with_duration(fill_dur)
                clip = concatenate_videoclips([clip, fill_clip], method="compose")
                logger.info("  Clip %d: Grok video (%.1fs) + fill (%.1fs)", i, grok_dur, fill_dur)
            else:
                logger.info("  Clip %d: Grok video (%.1fs)", i, clip.duration)
        elif cfg.ken_burns_enabled:
            clip = _make_ken_burns_clip(img_path, width, height, dur, cfg.ken_burns_zoom, i)
            logger.info("  Clip %d: Ken Burns image (%.1fs)", i, dur)
        else:
            clip = ImageClip(img_path).resized((width, height)).with_duration(dur)
            logger.info("  Clip %d: static image (%.1fs)", i, dur)

        if use_crossfade:
            effects = []
            if i < n_clips - 1:
                effects.append(CrossFadeOut(crossfade_s))
            if i > 0:
                effects.append(CrossFadeIn(crossfade_s))
            if effects:
                clip = clip.with_effects(effects)
        visual_clips.append(clip)

    if use_crossfade:
        video = concatenate_videoclips(
            visual_clips,
            method="compose",
            padding=-crossfade_s,
        )
        logger.info("  Crossfade: %.2fs between clips", crossfade_s)
    else:
        transition = min(cfg.transition_duration_s, min(scaled_durations) / 2)
        if len(visual_clips) > 1 and transition > 0:
            video = concatenate_videoclips(
                visual_clips,
                method="compose",
                padding=-transition,
            )
        else:
            video = concatenate_videoclips(visual_clips, method="compose")

    video = video.with_duration(actual_duration)

    # Scaled captions for both burned-in captions and SRT (same timeline as actual audio)
    caption_segments = short_data.get("caption_segments", [])
    target_dur = short_data.get("duration_target_s", 45)
    scaled_captions = (
        _scale_caption_segments(caption_segments, target_dur, actual_duration)
        if caption_segments and target_dur > 0
        else []
    )

    # --- Captions ---
    caption_clips = []
    if not cfg.captions_enabled:
        logger.info("  Captions disabled, skipping")
    else:
        bold_font = _find_bold_font()
        for cap in scaled_captions:
            text = cap["text"]
            start = cap["start_s"]
            end_t = min(cap["end_s"], actual_duration)
            dur = end_t - start
            if dur <= 0:
                continue
            try:
                txt_clip = (
                    TextClip(
                        text=text,
                        font_size=cfg.caption_font_size,
                        color="white",
                        font=bold_font,
                        stroke_color="black",
                        stroke_width=3,
                        size=(width - 80, None),
                        method="caption",
                        text_align="center",
                    )
                    .with_duration(dur)
                    .with_start(start)
                    .with_position(("center", height * 0.78))
                )
                caption_clips.append(txt_clip)
            except Exception as e:
                logger.warning("Caption render failed for '%s': %s", text, e)

    all_clips = [video] + caption_clips
    final = CompositeVideoClip(all_clips, size=(width, height))

    # --- Audio: narration + optional background music ---
    audio_layers = [audio_clip]

    bg_music_file = cfg.bg_music_path
    if not bg_music_file:
        tone = short_data.get("emotional_tone", "calming")
        music_dir = cfg.out_dir / "music"
        try:
            from .music import select_track
            auto_track = select_track(tone, music_dir)
            if auto_track:
                bg_music_file = str(auto_track)
        except Exception as e:
            logger.warning("Auto music selection failed: %s", e)

    if bg_music_file and Path(bg_music_file).exists():
        try:
            bg_clip = AudioFileClip(bg_music_file)
            if bg_clip.duration < actual_duration:
                loops_needed = int(actual_duration / bg_clip.duration) + 1
                from moviepy import concatenate_audioclips
                bg_clip = concatenate_audioclips([bg_clip] * loops_needed)
            bg_clip = bg_clip.subclipped(0, actual_duration).with_volume_scaled(cfg.bg_music_volume)
            audio_layers.append(bg_clip)
            logger.info("  Added background music: %s (volume: %.0f%%)",
                        bg_music_file, cfg.bg_music_volume * 100)
        except Exception as e:
            logger.warning("Failed to load background music: %s", e)

    if len(audio_layers) > 1:
        combined_audio = CompositeAudioClip(audio_layers)
        final = final.with_audio(combined_audio).with_duration(actual_duration)
    else:
        final = final.with_audio(audio_clip).with_duration(actual_duration)

    # --- Branded outro clip (optional) ---
    if getattr(cfg, "outro_enabled", False):
        outro_path: Path | None = getattr(cfg, "outro_path", None)
        # Prefer out_dir/assets (pipeline output) then project short_video/assets
        if outro_path is None:
            candidates = [
                cfg.out_dir / "assets" / "shorts_end.mp4",
                cfg.project_root / "short_video" / "assets" / "shorts_end.mp4",
            ]
            for c in candidates:
                if c.exists() and c.stat().st_size > 0:
                    outro_path = c
                    break
            if outro_path is None:
                placeholder_path = candidates[0]
                if not placeholder_path.exists() or placeholder_path.stat().st_size == 0:
                    _create_minimal_outro(placeholder_path, width, height)
                outro_path = placeholder_path if placeholder_path.exists() and placeholder_path.stat().st_size > 0 else None
        elif not Path(outro_path).exists() or Path(outro_path).stat().st_size == 0:
            candidate = cfg.out_dir / "assets" / "shorts_end.mp4"
            _create_minimal_outro(candidate, width, height)
            outro_path = candidate if candidate.exists() and candidate.stat().st_size > 0 else None
        if outro_path is not None and Path(outro_path).exists() and Path(outro_path).stat().st_size > 0:
            try:
                outro_clip = VideoFileClip(str(outro_path)).resized((width, height))
                logger.info("  Appending outro clip: %s", outro_path)
                # Simple concatenate; MoviePy will handle audio stitching
                from moviepy import concatenate_videoclips
                final = concatenate_videoclips([final, outro_clip], method="compose")
            except Exception as e:
                logger.warning("Failed to append outro clip %s: %s", outro_path, e)

    videos_dir.mkdir(parents=True, exist_ok=True)
    base_name = f"{short_id}_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
    out_path = videos_dir / f"{base_name}.mp4"

    logger.info("  Rendering %s (%.1fs, threads=%d, preset=%s) -> %s",
                short_id, actual_duration, cfg.render_threads, cfg.render_preset, out_path)
    final.write_videofile(
        str(out_path),
        fps=cfg.fps,
        codec="libx264",
        audio_codec="aac",
        threads=cfg.render_threads,
        preset=cfg.render_preset,
        logger=None,
    )

    if scaled_captions:
        srt_path = videos_dir / f"{base_name}.srt"
        _write_srt(scaled_captions, srt_path)
        logger.info("  Wrote SRT -> %s", srt_path)

    audio_clip.close()
    final.close()
    for raw_clip, temp_path in _grok_raw_clips_and_temps:
        try:
            raw_clip.close()
        except Exception:
            pass
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
    return out_path


def run_render(
    *,
    cfg: ShortsConfig,
    manifest_path: Path | None = None,
    short_ids: set[str] | None = None,
) -> list[Path]:
    """Render all (or selected) shorts to MP4."""
    mpath = manifest_path or (cfg.out_dir / "shorts_manifest.json")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    shorts = manifest.get("shorts", {})

    if short_ids:
        shorts = {k: v for k, v in shorts.items() if k in short_ids}

    assets_dir = cfg.out_dir / "assets"
    videos_dir = cfg.out_dir / "videos"
    rendered: list[Path] = []

    for i, (sid, short_data) in enumerate(shorts.items(), 1):
        logger.info("[%d/%d] Rendering %s", i, len(shorts), sid)
        try:
            out = render_short(
                short_data=short_data,
                assets_dir=assets_dir,
                videos_dir=videos_dir,
                cfg=cfg,
            )
            if out:
                rendered.append(out)
        except Exception:
            logger.exception("Failed to render %s", sid)
            if getattr(cfg, "strict_grok_required", False):
                raise

    logger.info("Rendered %d/%d shorts to %s", len(rendered), len(shorts), videos_dir)
    return rendered
