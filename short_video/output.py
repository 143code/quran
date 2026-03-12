"""Output data contract and manifest writer for the shorts module."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class VisualPromptEntry:
    description: str
    duration_s: float
    style: str = ""


@dataclass
class CaptionSegment:
    text: str
    start_s: float
    end_s: float


@dataclass
class ShortsScript:
    short_id: str
    format_type: str
    source_ref: str
    hook_text: str
    narration_text: str
    closing_text: str
    cta_text: str
    visual_prompts: list[VisualPromptEntry]
    caption_segments: list[CaptionSegment]
    duration_target_s: int
    emotional_tone: str
    metadata: dict[str, Any] = field(default_factory=dict)


_PHRASE_SPLIT_RE = re.compile(
    r"(?<=[.!?;:])\s+"          # after sentence-ending or clause punctuation
    r"|(?<=,)\s+"               # after commas
    r"|\s+(?=\b(?:and|but|or|so|for|yet|nor|then|because|when|while|if|that)\b)"  # before conjunctions
)


def _estimate_caption_segments(narration: str, duration_s: int) -> list[CaptionSegment]:
    """Split narration into phrase-level caption segments at natural boundaries.

    Splits at punctuation (. , ! ? ; :) and before common conjunctions,
    then enforces a 3-5 word target per chunk for readability.
    """
    narration = narration.strip()
    if not narration:
        return []

    raw_phrases = _PHRASE_SPLIT_RE.split(narration)
    raw_phrases = [p.strip() for p in raw_phrases if p.strip()]

    chunks: list[str] = []
    for phrase in raw_phrases:
        words = phrase.split()
        if len(words) <= 5:
            chunks.append(phrase)
        else:
            i = 0
            while i < len(words):
                end = min(i + 4, len(words))
                if end < len(words) and len(words) - end < 3:
                    end = len(words)
                chunks.append(" ".join(words[i:end]))
                i = end

    total_words = len(narration.split())
    time_per_word = duration_s / total_words if total_words > 0 else 0

    segments: list[CaptionSegment] = []
    word_offset = 0
    for chunk in chunks:
        chunk_words = len(chunk.split())
        start = word_offset * time_per_word
        end = min((word_offset + chunk_words) * time_per_word, float(duration_s))
        segments.append(CaptionSegment(
            text=chunk,
            start_s=round(start, 2),
            end_s=round(end, 2),
        ))
        word_offset += chunk_words

    return segments


def build_shorts_script(
    *,
    short_id: str,
    format_type: str,
    source_ref: str,
    hook_text: str,
    body_text: str,
    closing_text: str,
    cta_text: str,
    visual_prompts_raw: list[dict[str, Any]],
    duration_target_s: int,
    emotional_tone: str,
    metadata: dict[str, Any] | None = None,
    max_segment_duration_s: float = 6.0,
) -> ShortsScript:
    """Assemble a complete ShortsScript from generation outputs."""
    narration = f"{hook_text} {body_text} {closing_text} {cta_text}".strip()

    word_count = len(narration.split())
    expected_wps = 2.5
    expected_words = int(duration_target_s * expected_wps)
    ratio = word_count / expected_words if expected_words else 0
    if ratio < 0.75:
        logger.warning(
            "[%s] Narration is only %d words (expected ~%d for %ds at %.1f wps). "
            "Audio will be significantly shorter than target.",
            short_id, word_count, expected_words, duration_target_s, expected_wps,
        )

    default_dur = duration_target_s / max(len(visual_prompts_raw), 1)
    visuals = [
        VisualPromptEntry(
            description=vp.get("description", ""),
            duration_s=min(
                float(vp.get("duration_s", default_dur)),
                max_segment_duration_s,
            ),
            style=vp.get("style", ""),
        )
        for vp in visual_prompts_raw
    ]

    captions = _estimate_caption_segments(narration, duration_target_s)

    return ShortsScript(
        short_id=short_id,
        format_type=format_type,
        source_ref=source_ref,
        hook_text=hook_text,
        narration_text=narration,
        closing_text=closing_text,
        cta_text=cta_text,
        visual_prompts=visuals,
        caption_segments=captions,
        duration_target_s=duration_target_s,
        emotional_tone=emotional_tone,
        metadata=metadata or {},
    )


def build_manifest(
    *,
    source_path: Path,
    out_dir: Path,
    config_summary: dict[str, Any],
    scripts: list[ShortsScript],
) -> dict[str, Any]:
    return {
        "module": "short_video",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_segments_path": str(source_path),
        "out_dir": str(out_dir),
        "config": config_summary,
        "total_shorts": len(scripts),
        "shorts": {s.short_id: asdict(s) for s in scripts},
    }


def write_manifest(*, path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
