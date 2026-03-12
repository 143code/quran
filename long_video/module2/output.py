from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SceneAudio:
    path: str | None
    duration_s: float | None
    language_code: str | None
    voice_name: str | None
    sample_rate_hz: int | None


@dataclass(frozen=True)
class SceneVisual:
    path: str | None
    model: str | None
    prompt: str | None
    aspect_ratio: str | None
    safety_filter_level: str | None
    person_generation: str | None


@dataclass(frozen=True)
class SceneAssets:
    segment_id: str
    title: str
    input_hash: str
    narration_text: str
    visual_prompt: str
    status: str  # planned | generated | cached | failed
    audio: SceneAudio
    visual: SceneVisual
    errors: list[str]


def compute_scene_hash(data: dict[str, Any]) -> str:
    blob = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def read_existing_manifest(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_manifest(*, path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def build_manifest_payload(
    *,
    source_segments_path: Path,
    out_dir: Path,
    run_config: dict[str, Any],
    scenes: list[SceneAssets],
) -> dict[str, Any]:
    return {
        "module": "module2",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_segments_path": str(source_segments_path),
        "out_dir": str(out_dir),
        "run_config": run_config,
        "scenes": {s.segment_id: asdict(s) for s in scenes},
    }

