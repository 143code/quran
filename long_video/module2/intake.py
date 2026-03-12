from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SegmentInput:
    segment_id: str
    title: str
    full_text: str
    raw: dict[str, Any]


def read_segments_json(path: Path) -> list[SegmentInput]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    segments_raw = payload.get("segments", [])
    segments: list[SegmentInput] = []
    for s in segments_raw:
        segment_id = str(s.get("segment_id", "")).strip()
        if not segment_id:
            continue
        title = str(s.get("title", segment_id)).strip() or segment_id
        full_text = str(s.get("full_text", "")).strip()
        segments.append(
            SegmentInput(
                segment_id=segment_id,
                title=title,
                full_text=full_text,
                raw=s,
            )
        )
    return segments

