from __future__ import annotations

import argparse
import logging
import sys
import uuid
from pathlib import Path

from common.logging_utils import set_log_context, setup_logging

from .cleaner import clean_text_preserve_lines
from .config import default_config
from .intake import read_text_file
from .output import validate_segments, write_segments_json
from .segmenter import (
    parse_verses_from_lines,
    segment_chapter_by_verses,
    segment_genesis1_by_sentences,
    segment_genesis1_by_verses,
)


def _parse_args() -> argparse.Namespace:
    cfg = default_config()
    p = argparse.ArgumentParser(description="Module 1: Genesis 1 segmentation pipeline")
    p.add_argument("--input", type=Path, default=cfg.input_path, help="Path to Genesis chapter text")
    p.add_argument("--output", type=Path, default=cfg.output_path, help="Output JSON path")
    p.add_argument("--spacy-model", type=str, default=cfg.spacy_model, help="spaCy model name")
    p.add_argument(
        "--strategy",
        type=str,
        default=cfg.segmentation_strategy,
        choices=("auto", "verse", "sentence"),
        help="Segmentation strategy",
    )
    return p.parse_args()


logger = logging.getLogger(__name__)


def main() -> int:
    run_id = uuid.uuid4().hex[:8]
    setup_logging(
        app_name="long_video_module1",
        run_id=run_id,
        max_bytes=10_000_000,
        backup_count=5,
    )
    try:
        args = _parse_args()
        set_log_context(module="module1", input_path=str(args.input))

        intake = read_text_file(args.input)
        cleaned = clean_text_preserve_lines(intake.text)

        verses = parse_verses_from_lines(cleaned)
        segments = []

        # Determine chapter from parsed verses (e.g. all same chapter in single-chapter file).
        chapters = {v.chapter for v in verses}
        if len(chapters) == 1:
            chapter = next(iter(chapters))
        else:
            chapter = min(chapters) if chapters else 1

        if chapter == 1:
            if args.strategy in ("auto", "verse") and verses:
                try:
                    segments, _ = segment_genesis1_by_verses(verses, spacy_model=args.spacy_model)
                except Exception:
                    if args.strategy == "verse":
                        raise
            if not segments:
                segments, _ = segment_genesis1_by_sentences(cleaned, spacy_model=args.spacy_model)
        else:
            # Generic verse-per-segment for other chapters (e.g. Genesis 2).
            segments = segment_chapter_by_verses(verses, chapter)
            if not segments:
                raise ValueError(f"No verses found for chapter {chapter}")

        validation = validate_segments(segments)
        write_segments_json(
            segments=segments,
            output_path=args.output,
            source_path=args.input,
            spacy_model=args.spacy_model,
            validation=validation,
        )

        if not validation.ok:
            logger.error("Validation failed")
            for issue in validation.issues:
                logger.warning("[%s] %s", issue.code, issue.message)
            return 2

        logger.info("Wrote %d segments to %s", len(segments), args.output)
        return 0
    except Exception:
        logger.exception(
            "Module 1 pipeline failed",
            extra={"run_id": run_id},
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

