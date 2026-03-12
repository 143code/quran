"""Read a Module 1-style segments.json and prepare per-format inputs for shorts.

The segments file can be either:
- the main Module 1 output at output/segments.json, or
- a per-short file under output/shorts/<shorts_folder>/segments.json
  created for a single custom short (e.g. a specific emotional verse).

Each format type needs different granularity:
- verse_of_day   → one ShortsInput per individual verse
- did_you_know   → one ShortsInput per segment (passage-level)
- character_profile → one ShortsInput per segment with character extraction
- modern_application → one ShortsInput per segment (teaching-level)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class VerseRecord:
    chapter: int
    verse: int
    text: str


@dataclass(frozen=True)
class ShortsInput:
    """Single unit of input for one Short."""

    input_id: str
    format_type: str
    source_ref: str
    verse_text: str
    title: str
    segment_id: str
    extra: dict[str, str] = field(default_factory=dict)


def _parse_segments_json(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload.get("segments", [])


def _extract_book_name(source_path: str) -> str:
    """Best-effort extraction of book name from source_path field."""
    # Quran: data/Quran_Surah_44.txt
    if "Quran_Surah" in source_path or "quran_surah" in source_path:
        return "Quran"
    # Legacy: XXX_Chapter (for backwards compat if any remain)
    match = re.search(r"([A-Za-z_]+)_Chapter", source_path)
    if match:
        return match.group(1).replace("_", " ")
    return "Quran"


def _verses_from_segment(seg: dict[str, Any]) -> list[VerseRecord]:
    raw_verses = seg.get("verses") or []
    return [
        VerseRecord(chapter=v["chapter"], verse=v["verse"], text=v["text"])
        for v in raw_verses
        if isinstance(v, dict) and "chapter" in v and "verse" in v and "text" in v
    ]


def _guess_character(title: str, full_text: str) -> str | None:
    """Heuristic: look for proper nouns in the title/text that suggest a character."""
    known = [
        "Muhammad", "Moses", "Abraham", "Noah", "Lot", "Pharaoh",
        "Hud", "Salih", "Ibrahim", "Musa", "Isa", "Adam", "Eve",
        "David", "Solomon", "Joseph", "Jacob", "Isaac", "Mary",
    ]
    combined = f"{title} {full_text}"
    for name in known:
        if name in combined:
            return name
    return None


# ---------------------------------------------------------------------------
# Public API — prepare inputs for each format type
# ---------------------------------------------------------------------------

def prepare_verse_of_day(
    segments: list[dict[str, Any]],
    book: str,
) -> list[ShortsInput]:
    """One Short per individual verse."""
    inputs: list[ShortsInput] = []
    for seg in segments:
        seg_id = seg.get("segment_id", "unknown")
        for v in _verses_from_segment(seg):
            ref = f"{book} {v.chapter}:{v.verse}"
            inputs.append(ShortsInput(
                input_id=f"votd_{book.lower().replace(' ', '_')}_{v.chapter}_{v.verse}",
                format_type="verse_of_day",
                source_ref=ref,
                verse_text=v.text,
                title=seg.get("title", ref),
                segment_id=seg_id,
            ))
    return inputs


def prepare_did_you_know(
    segments: list[dict[str, Any]],
    book: str,
) -> list[ShortsInput]:
    """One Short per segment (passage-level)."""
    inputs: list[ShortsInput] = []
    for seg in segments:
        seg_id = seg.get("segment_id", "unknown")
        verse_range = seg.get("verse_range", "")
        ref = f"{book} {verse_range}" if verse_range else book
        full_text = seg.get("full_text", "")
        title = seg.get("title", seg_id)
        inputs.append(ShortsInput(
            input_id=f"dyk_{seg_id}",
            format_type="did_you_know",
            source_ref=ref,
            verse_text=full_text,
            title=title,
            segment_id=seg_id,
            extra={"topic": title},
        ))
    return inputs


def prepare_character_profile(
    segments: list[dict[str, Any]],
    book: str,
) -> list[ShortsInput]:
    """One Short per segment where a character can be identified."""
    inputs: list[ShortsInput] = []
    seen_characters: set[str] = set()
    for seg in segments:
        seg_id = seg.get("segment_id", "unknown")
        full_text = seg.get("full_text", "")
        title = seg.get("title", seg_id)
        character = _guess_character(title, full_text)
        if not character or character in seen_characters:
            continue
        seen_characters.add(character)
        verse_range = seg.get("verse_range", "")
        ref = f"{book} {verse_range}" if verse_range else book
        inputs.append(ShortsInput(
            input_id=f"char_{character.lower()}_{seg_id}",
            format_type="character_profile",
            source_ref=ref,
            verse_text=full_text,
            title=title,
            segment_id=seg_id,
            extra={"character_name": character},
        ))
    return inputs


def prepare_modern_application(
    segments: list[dict[str, Any]],
    book: str,
) -> list[ShortsInput]:
    """One Short per segment (teaching-level)."""
    inputs: list[ShortsInput] = []
    for seg in segments:
        seg_id = seg.get("segment_id", "unknown")
        verse_range = seg.get("verse_range", "")
        ref = f"{book} {verse_range}" if verse_range else book
        full_text = seg.get("full_text", "")
        title = seg.get("title", seg_id)
        inputs.append(ShortsInput(
            input_id=f"app_{seg_id}",
            format_type="modern_application",
            source_ref=ref,
            verse_text=full_text,
            title=title,
            segment_id=seg_id,
        ))
    return inputs


FORMAT_PREPARERS = {
    "verse_of_day": prepare_verse_of_day,
    "did_you_know": prepare_did_you_know,
    "character_profile": prepare_character_profile,
    "modern_application": prepare_modern_application,
}


def load_shorts_inputs(
    segments_path: Path,
    format_types: tuple[str, ...] | list[str],
) -> list[ShortsInput]:
    """Load segments.json and produce ShortsInput items for requested formats."""
    raw = json.loads(segments_path.read_text(encoding="utf-8"))
    segments = raw.get("segments", [])
    source_path = raw.get("source_path", "")
    book = _extract_book_name(source_path)

    all_inputs: list[ShortsInput] = []
    for fmt in format_types:
        preparer = FORMAT_PREPARERS.get(fmt)
        if preparer:
            all_inputs.extend(preparer(segments, book))
    return all_inputs
