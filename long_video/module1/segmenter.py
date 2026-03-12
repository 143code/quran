from __future__ import annotations

import re
from dataclasses import dataclass

from .tokenize import TokenizeResult, spacy_sentence_tokenize


@dataclass(frozen=True)
class Verse:
    chapter: int
    verse: int
    text: str


@dataclass(frozen=True)
class Segment:
    segment_id: str
    day_or_theme: str
    title: str
    verse_range: str | None
    verses: list[Verse] | None
    sentences: list[str]
    full_text: str


_VERSE_LINE_RE = re.compile(r"^\s*(?P<chapter>\d+):(?P<verse>\d+)\s+(?P<text>.+?)\s*$")


GENESIS1_DAY_RANGES: list[tuple[str, str, int, int]] = [
    ("intro", "Creation begins", 1, 2),
    ("day_1", "Day 1: Light and darkness", 3, 5),
    ("day_2", "Day 2: Sky and waters", 6, 8),
    ("day_3", "Day 3: Land, seas, vegetation", 9, 13),
    ("day_4", "Day 4: Lights in the heavens", 14, 19),
    ("day_5", "Day 5: Sea creatures and birds", 20, 23),
    ("day_6", "Day 6: Land animals and mankind", 24, 31),
]


def parse_verses_from_lines(text: str) -> list[Verse]:
    verses: list[Verse] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        m = _VERSE_LINE_RE.match(line)
        if not m:
            continue
        verses.append(
            Verse(
                chapter=int(m.group("chapter")),
                verse=int(m.group("verse")),
                text=m.group("text").strip(),
            )
        )
    return verses


def segment_genesis1_by_verses(
    verses: list[Verse], *, spacy_model: str
) -> tuple[list[Segment], TokenizeResult]:
    if not verses:
        raise ValueError("No verses parsed (expected lines like '1:1 ...').")

    by_verse_num: dict[int, Verse] = {
        v.verse: v for v in verses if v.chapter == 1 and 1 <= v.verse <= 31
    }
    missing = [n for n in range(1, 32) if n not in by_verse_num]
    if missing:
        raise ValueError(f"Missing Genesis 1 verses: {missing}")

    segments: list[Segment] = []
    all_sentences: list[str] = []
    for label, title, start_v, end_v in GENESIS1_DAY_RANGES:
        seg_verses = [by_verse_num[n] for n in range(start_v, end_v + 1)]
        full_text = " ".join(v.text for v in seg_verses).strip()
        tok = spacy_sentence_tokenize(full_text, model=spacy_model)
        all_sentences.extend(tok.sentences)
        segments.append(
            Segment(
                segment_id=label,
                day_or_theme=label,
                title=title,
                verse_range=f"1:{start_v}-1:{end_v}",
                verses=seg_verses,
                sentences=tok.sentences,
                full_text=full_text,
            )
        )

    combined_text = " ".join(s.full_text for s in segments).strip()
    combined_tok = spacy_sentence_tokenize(combined_text, model=spacy_model)
    return segments, combined_tok


def segment_chapter_by_verses(verses: list[Verse], chapter: int) -> list[Segment]:
    """One segment per verse for a given chapter. Used for non-Genesis-1 chapters."""
    by_verse: dict[int, Verse] = {v.verse: v for v in verses if v.chapter == chapter}
    if not by_verse:
        return []
    verse_nums = sorted(by_verse.keys())
    segments: list[Segment] = []
    for v_num in verse_nums:
        v = by_verse[v_num]
        seg_id = f"v_{v_num}"
        verse_range = f"{chapter}:{v_num}"
        title = f"Genesis {verse_range}"
        segments.append(
            Segment(
                segment_id=seg_id,
                day_or_theme=seg_id,
                title=title,
                verse_range=verse_range,
                verses=[v],
                sentences=[v.text],
                full_text=v.text,
            )
        )
    return segments


_DAY_MARKERS: list[tuple[str, str]] = [
    ("day_1", "first day"),
    ("day_2", "second day"),
    ("day_3", "third day"),
    ("day_4", "fourth day"),
    ("day_5", "fifth day"),
    ("day_6", "sixth day"),
]


def segment_genesis1_by_sentences(
    text: str, *, spacy_model: str
) -> tuple[list[Segment], TokenizeResult]:
    tok = spacy_sentence_tokenize(text, model=spacy_model)
    sents = tok.sentences
    if not sents:
        return [], tok

    lower = [s.lower() for s in sents]
    idx_map: dict[str, int] = {}
    for label, marker in _DAY_MARKERS:
        for i, s in enumerate(lower):
            if marker in s:
                idx_map[label] = i
                break

    # Build boundaries in day order where markers exist.
    boundaries: list[tuple[str, int]] = [(k, idx_map[k]) for k, _ in _DAY_MARKERS if k in idx_map]
    boundaries.sort(key=lambda x: x[1])

    segments: list[Segment] = []
    start = 0
    if boundaries:
        first_label, first_idx = boundaries[0]
        intro_sents = sents[: first_idx + 1]
        intro_text = " ".join(intro_sents).strip()
        segments.append(
            Segment(
                segment_id="intro",
                day_or_theme="intro",
                title="Creation begins",
                verse_range=None,
                verses=None,
                sentences=intro_sents,
                full_text=intro_text,
            )
        )
        start = first_idx + 1
    else:
        segments.append(
            Segment(
                segment_id="intro",
                day_or_theme="intro",
                title="Creation begins",
                verse_range=None,
                verses=None,
                sentences=sents,
                full_text=" ".join(sents).strip(),
            )
        )
        return segments, tok

    # Days: slice from start to next marker (inclusive), last day to end.
    for b_i, (label, idx) in enumerate(boundaries):
        end = boundaries[b_i + 1][1] if b_i + 1 < len(boundaries) else len(sents) - 1
        day_sents = sents[start : end + 1]
        if day_sents:
            segments.append(
                Segment(
                    segment_id=label,
                    day_or_theme=label,
                    title=label.replace("_", " ").title(),
                    verse_range=None,
                    verses=None,
                    sentences=day_sents,
                    full_text=" ".join(day_sents).strip(),
                )
            )
        start = end + 1

    return segments, tok

