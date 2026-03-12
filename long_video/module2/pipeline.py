from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

from .config import Module2Config
from .intake import SegmentInput, read_segments_json
from .output import (
    SceneAssets,
    SceneAudio,
    SceneVisual,
    build_manifest_payload,
    compute_scene_hash,
    read_existing_manifest,
    write_manifest,
)
from .prompts import default_narration_text, default_visual_prompt
from .providers.google_tts import GoogleCloudTts
from .providers.vertex_imagen import VertexImagen


def _files_exist(*paths: Path) -> bool:
    return all(p.exists() for p in paths)


def _resolve_scene_cached_status(
    *,
    existing_manifest: dict | None,
    segment_id: str,
    input_hash: str,
    audio_path: Path | None,
    visual_path: Path | None,
) -> bool:
    if not existing_manifest:
        return False
    scenes = existing_manifest.get("scenes") or {}
    prev = scenes.get(segment_id)
    if not isinstance(prev, dict):
        return False
    if prev.get("input_hash") != input_hash:
        return False
    prev_status = prev.get("status")
    if prev_status not in ("generated", "cached"):
        return False
    checks: list[Path] = []
    if audio_path is not None:
        checks.append(audio_path)
    if visual_path is not None:
        checks.append(visual_path)
    return _files_exist(*checks) if checks else True


def run_module2(
    *,
    cfg: Module2Config,
    input_path: Path | None = None,
    out_dir: Path | None = None,
    limit_scenes: set[str] | None = None,
    skip_audio: bool = False,
    skip_visuals: bool = False,
    dry_run: bool = False,
    concurrency: int = 1,
    audio_ext: str = "wav",
) -> Path:
    source_path = input_path or cfg.input_path
    out = out_dir or cfg.out_dir

    audio_dir = out / "audio"
    visuals_dir = out / "visuals"
    manifest_path = out / "assets_manifest.json"

    segments = read_segments_json(source_path)
    if limit_scenes:
        segments = [s for s in segments if s.segment_id in limit_scenes]

    existing = read_existing_manifest(manifest_path)

    run_config = {
        "gcp_project": cfg.gcp_project,
        "vertex_location": cfg.vertex_location,
        "language_code": cfg.language_code,
        "voice_name": cfg.voice_name,
        "tts_sample_rate_hz": cfg.tts_sample_rate_hz,
        "imagen_model": cfg.imagen_model,
        "image_aspect_ratio": cfg.image_aspect_ratio,
        "safety_filter_level": cfg.safety_filter_level,
        "person_generation": cfg.person_generation,
        "skip_audio": skip_audio,
        "skip_visuals": skip_visuals,
        "dry_run": dry_run,
        "concurrency": concurrency,
    }

    def process(seg: SegmentInput) -> SceneAssets:
        narration = default_narration_text(segment_full_text=seg.full_text, segment_raw=seg.raw)
        prompt = default_visual_prompt(title=seg.title, narration_text=narration, segment_raw=seg.raw)

        audio_path = None if skip_audio else (audio_dir / f"{seg.segment_id}.{audio_ext.lstrip('.')}")
        visual_path = None if skip_visuals else (visuals_dir / f"{seg.segment_id}.png")

        input_hash = compute_scene_hash(
            {
                "segment_id": seg.segment_id,
                "title": seg.title,
                "narration_text": narration,
                "visual_prompt": prompt,
                "gcp_project": cfg.gcp_project,
                "vertex_location": cfg.vertex_location,
                "language_code": cfg.language_code,
                "voice_name": cfg.voice_name,
                "tts_sample_rate_hz": cfg.tts_sample_rate_hz,
                "imagen_model": cfg.imagen_model,
                "image_aspect_ratio": cfg.image_aspect_ratio,
                "safety_filter_level": cfg.safety_filter_level,
                "person_generation": cfg.person_generation,
                "skip_audio": skip_audio,
                "skip_visuals": skip_visuals,
            }
        )

        if _resolve_scene_cached_status(
            existing_manifest=existing,
            segment_id=seg.segment_id,
            input_hash=input_hash,
            audio_path=audio_path,
            visual_path=visual_path,
        ):
            return SceneAssets(
                segment_id=seg.segment_id,
                title=seg.title,
                input_hash=input_hash,
                narration_text=narration,
                visual_prompt=prompt,
                status="cached",
                audio=SceneAudio(
                    path=None if audio_path is None else str(audio_path),
                    duration_s=None,
                    language_code=cfg.language_code if audio_path is not None else None,
                    voice_name=cfg.voice_name if audio_path is not None else None,
                    sample_rate_hz=cfg.tts_sample_rate_hz if audio_path is not None else None,
                ),
                visual=SceneVisual(
                    path=None if visual_path is None else str(visual_path),
                    model=cfg.imagen_model if visual_path is not None else None,
                    prompt=prompt if visual_path is not None else None,
                    aspect_ratio=cfg.image_aspect_ratio if visual_path is not None else None,
                    safety_filter_level=cfg.safety_filter_level if visual_path is not None else None,
                    person_generation=cfg.person_generation if visual_path is not None else None,
                ),
                errors=[],
            )

        if dry_run:
            return SceneAssets(
                segment_id=seg.segment_id,
                title=seg.title,
                input_hash=input_hash,
                narration_text=narration,
                visual_prompt=prompt,
                status="planned",
                audio=SceneAudio(
                    path=None if audio_path is None else str(audio_path),
                    duration_s=None,
                    language_code=cfg.language_code if audio_path is not None else None,
                    voice_name=cfg.voice_name if audio_path is not None else None,
                    sample_rate_hz=cfg.tts_sample_rate_hz if audio_path is not None else None,
                ),
                visual=SceneVisual(
                    path=None if visual_path is None else str(visual_path),
                    model=cfg.imagen_model if visual_path is not None else None,
                    prompt=prompt if visual_path is not None else None,
                    aspect_ratio=cfg.image_aspect_ratio if visual_path is not None else None,
                    safety_filter_level=cfg.safety_filter_level if visual_path is not None else None,
                    person_generation=cfg.person_generation if visual_path is not None else None,
                ),
                errors=[],
            )

        errors: list[str] = []
        audio_meta = SceneAudio(path=None, duration_s=None, language_code=None, voice_name=None, sample_rate_hz=None)
        visual_meta = SceneVisual(
            path=None,
            model=None,
            prompt=None,
            aspect_ratio=None,
            safety_filter_level=None,
            person_generation=None,
        )

        try:
            if audio_path is not None:
                tts = GoogleCloudTts()
                res = tts.synthesize(
                    text=narration,
                    out_path=audio_path,
                    language_code=cfg.language_code,
                    voice_name=cfg.voice_name,
                    sample_rate_hz=cfg.tts_sample_rate_hz,
                )
                audio_meta = SceneAudio(
                    path=str(res.audio_path),
                    duration_s=res.duration_s,
                    language_code=res.language_code,
                    voice_name=res.voice_name,
                    sample_rate_hz=res.sample_rate_hz,
                )
        except Exception as e:
            errors.append(f"audio: {e!r}")

        try:
            if visual_path is not None:
                imagen = VertexImagen()
                res = imagen.generate_image_to_png(
                    prompt=prompt,
                    out_path=visual_path,
                    gcp_project=cfg.gcp_project,
                    vertex_location=cfg.vertex_location,
                    model=cfg.imagen_model,
                    aspect_ratio=cfg.image_aspect_ratio,
                    safety_filter_level=cfg.safety_filter_level,
                    person_generation=cfg.person_generation,
                )
                visual_meta = SceneVisual(
                    path=str(res.image_path),
                    model=res.model,
                    prompt=res.prompt,
                    aspect_ratio=res.aspect_ratio,
                    safety_filter_level=res.safety_filter_level,
                    person_generation=res.person_generation,
                )
        except Exception as e:
            errors.append(f"visual: {e!r}")

        status = "generated" if not errors else "failed"
        return SceneAssets(
            segment_id=seg.segment_id,
            title=seg.title,
            input_hash=input_hash,
            narration_text=narration,
            visual_prompt=prompt,
            status=status,
            audio=audio_meta,
            visual=visual_meta,
            errors=errors,
        )

    scenes: list[SceneAssets] = []
    workers = max(1, int(concurrency or 1))
    if workers == 1:
        for s in segments:
            scenes.append(process(s))
    else:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(process, s): s.segment_id for s in segments}
            for fut in as_completed(futures):
                scenes.append(fut.result())
        scenes.sort(key=lambda s: s.segment_id)

    manifest = build_manifest_payload(
        source_segments_path=source_path,
        out_dir=out,
        run_config=run_config,
        scenes=scenes,
    )
    write_manifest(path=manifest_path, manifest=manifest)
    return manifest_path


def generate_tts_sample(
    *,
    cfg: Module2Config,
    segments_path: Path,
    out_path: Path,
    sample_segment_id: str = "intro",
    dry_run: bool = False,
) -> tuple[Path, str]:
    """Generate a single-segment TTS sample (useful for Telegram)."""
    segments = read_segments_json(segments_path)
    seg = next((s for s in segments if s.segment_id == sample_segment_id), None)
    if not seg:
        raise ValueError(f"Segment {sample_segment_id!r} not found in {segments_path}")

    narration = default_narration_text(segment_full_text=seg.full_text, segment_raw=seg.raw)
    if dry_run:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # Do not create fake audio; just return planned.
        return out_path, narration

    tts = GoogleCloudTts()
    tts.synthesize(
        text=narration,
        out_path=out_path,
        language_code=cfg.language_code,
        voice_name=cfg.voice_name,
        sample_rate_hz=cfg.tts_sample_rate_hz,
    )
    return out_path, narration

