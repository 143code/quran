from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SingleVerseSpec:
    """Specification for a single-verse custom short input.

    This mirrors the structure of Module 1 output but for a single segment:
    - one segment in the `segments` array
    - one verse in `verses`
    - `full_text` and `sentences` derived from the verse text
    """

    book: str
    chapter: int
    verse: int
    text: str
    title: str
    segment_id: str
    day_or_theme: str = "custom"


def build_single_verse_payload(spec: SingleVerseSpec, *, source_path_hint: Path | None = None) -> dict[str, Any]:
    """Build a Module-1-compatible segments.json payload for a single verse.

    The shape matches long_video.module1 output so that short_video.intake
    can consume it without any special cases.
    """
    # Use a best-effort source_path hint so downstream tools and logs can
    # still report where this came from (e.g. data/Quran_Surah_44.txt).
    if source_path_hint is None:
        # Fallback to a synthetic path that still encodes the book + chapter.
        safe_book = spec.book.replace(" ", "_")
        source_path_hint = Path("data") / f"{safe_book}_Chapter_{spec.chapter}.txt"

    now = datetime.now(timezone.utc).isoformat()
    verse_record = {
        "chapter": spec.chapter,
        "verse": spec.verse,
        "text": spec.text,
    }
    segment = {
        "segment_id": spec.segment_id,
        "day_or_theme": spec.day_or_theme,
        "title": spec.title,
        "verse_range": f"{spec.chapter}:{spec.verse}-{spec.chapter}:{spec.verse}",
        "verses": [verse_record],
        "sentences": [spec.text],
        "full_text": spec.text,
    }
    return {
        "module": "module1",
        "source_path": str(source_path_hint),
        "generated_at": now,
        "spacy_model": "en_core_web_sm",
        "validation": {
            "ok": True,
            "issues": [],
        },
        "segments": [segment],
    }


def write_single_verse_segments(out_dir: Path, spec: SingleVerseSpec, *, source_path_hint: Path | None = None) -> Path:
    """Create out_dir/segments.json for a custom short and return the path.

    This is the recommended way to prepare per-short inputs:

        from pathlib import Path
        from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments

        out_dir = Path(\"output/shorts/shorts_quran_dukhan_day_of_revenge\")
        spec = SingleVerseSpec(
            book=\"Quran\",
            chapter=44,
            verse=16,
            text=\"On the Day We will deal you the fiercest blow, We will surely inflict punishment.\",
            title=\"The Day of the Fiercest Blow\",
            segment_id=\"quran_dukhan_day_of_revenge\",
        )
        segments_path = write_single_verse_segments(out_dir, spec)

    The returned *segments_path* can then be passed to short_video.run_shorts
    via --input, or discovered automatically via --use-local-segments.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = build_single_verse_payload(spec, source_path_hint=source_path_hint)
    segments_path = out_dir / "segments.json"
    segments_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return segments_path


# ---------------------------------------------------------------------------
# Multi-verse support (e.g. Al-Anfal 8:9-10)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class QuranMultiVerseSpec:
    """Specification for a multi-verse custom short (e.g. Al-Anfal 8:9-10).

    Produces one segment with combined text so verse_of_day yields a single short.
    """

    book: str
    chapter: int
    verses: list[tuple[int, str]]  # (verse_number, text)
    title: str
    segment_id: str
    day_or_theme: str = "custom"


def build_multi_verse_payload(
    spec: QuranMultiVerseSpec, *, source_path_hint: Path | None = None
) -> dict[str, Any]:
    """Build a Module-1-compatible segments.json payload for multiple verses.

    Uses a single verse record with combined text so verse_of_day produces one short.
    """
    if source_path_hint is None:
        safe_book = spec.book.replace(" ", "_")
        source_path_hint = Path("data") / f"{safe_book}_Surah_{spec.chapter}.txt"

    now = datetime.now(timezone.utc).isoformat()
    combined = " ".join(t[1] for t in spec.verses)
    first_verse = spec.verses[0][0]
    last_verse = spec.verses[-1][0]

    verse_record = {
        "chapter": spec.chapter,
        "verse": first_verse,
        "text": combined,
    }
    segment = {
        "segment_id": spec.segment_id,
        "day_or_theme": spec.day_or_theme,
        "title": spec.title,
        "verse_range": f"{spec.chapter}:{first_verse}-{spec.chapter}:{last_verse}",
        "verses": [verse_record],
        "sentences": [t[1] for t in spec.verses],
        "full_text": combined,
    }
    return {
        "module": "module1",
        "source_path": str(source_path_hint),
        "generated_at": now,
        "spacy_model": "en_core_web_sm",
        "validation": {"ok": True, "issues": []},
        "segments": [segment],
    }


def write_multi_verse_segments(
    out_dir: Path, spec: QuranMultiVerseSpec, *, source_path_hint: Path | None = None
) -> Path:
    """Create out_dir/segments.json for a multi-verse custom short and return the path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = build_multi_verse_payload(spec, source_path_hint=source_path_hint)
    segments_path = out_dir / "segments.json"
    segments_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return segments_path
