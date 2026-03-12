from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .segmenter import Segment, Verse


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    issues: list[ValidationIssue]


GENESIS1_REQUIRED_IDS = frozenset({"intro", "day_1", "day_2", "day_3", "day_4", "day_5", "day_6"})


def validate_segments(segments: list[Segment]) -> ValidationResult:
    issues: list[ValidationIssue] = []
    if not segments:
        issues.append(ValidationIssue(code="no_segments", message="No segments were produced."))
        return ValidationResult(ok=False, issues=issues)

    ids = [s.segment_id for s in segments]
    if len(ids) != len(set(ids)):
        issues.append(ValidationIssue(code="duplicate_ids", message="Segment IDs are not unique."))

    is_genesis1 = set(ids) == GENESIS1_REQUIRED_IDS
    if not is_genesis1:
        # Generic validation: no required segment set; we only check verse coverage below.
        pass

    # Verse coverage checks if verse-aware.
    verse_aware = all(s.verses is not None for s in segments)
    if verse_aware:
        seen: set[tuple[int, int]] = set()
        chapters: set[int] = set()
        for seg in segments:
            assert seg.verses is not None
            for v in seg.verses:
                chapters.add(v.chapter)
                key = (v.chapter, v.verse)
                if key in seen:
                    issues.append(
                        ValidationIssue(
                            code="overlap",
                            message=f"Verse {v.chapter}:{v.verse} appears in multiple segments.",
                        )
                    )
                seen.add(key)

        if len(chapters) > 1:
            issues.append(
                ValidationIssue(
                    code="mixed_chapters",
                    message=f"Segments contain multiple chapters: {sorted(chapters)}.",
                )
            )
        elif chapters:
            ch = next(iter(chapters))
            # Genesis 1 has 31 verses; other chapters use generic expectation (infer from segments).
            if is_genesis1:
                expected_verses = set(range(1, 32))
            else:
                expected_verses = {v for c, v in seen if c == ch}
                # Expect contiguous 1..N for that chapter.
                if expected_verses:
                    max_v = max(expected_verses)
                    expected_verses = set(range(1, max_v + 1))
            missing = expected_verses - {v for c, v in seen if c == ch}
            if missing:
                issues.append(
                    ValidationIssue(
                        code="missing_verses",
                        message=f"Missing verses from segmentation: {sorted(missing)}.",
                    )
                )
    elif is_genesis1:
        issues.append(
            ValidationIssue(
                code="unexpected_segment_set",
                message=f"Expected segments {sorted(GENESIS1_REQUIRED_IDS)}; got {sorted(set(ids))}.",
            )
        )

    ok = len(issues) == 0
    return ValidationResult(ok=ok, issues=issues)


def _verse_to_dict(v: Verse) -> dict:
    return {"chapter": v.chapter, "verse": v.verse, "text": v.text}


def _segment_to_dict(s: Segment) -> dict:
    return {
        "segment_id": s.segment_id,
        "day_or_theme": s.day_or_theme,
        "title": s.title,
        "verse_range": s.verse_range,
        "verses": None if s.verses is None else [_verse_to_dict(v) for v in s.verses],
        "sentences": s.sentences,
        "full_text": s.full_text,
    }


def write_segments_json(
    *,
    segments: list[Segment],
    output_path: Path,
    source_path: Path,
    spacy_model: str,
    validation: ValidationResult,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "module": "module1",
        "source_path": str(source_path),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "spacy_model": spacy_model,
        "validation": {
            "ok": validation.ok,
            "issues": [asdict(i) for i in validation.issues],
        },
        "segments": [_segment_to_dict(s) for s in segments],
    }

    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

