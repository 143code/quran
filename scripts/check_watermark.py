"""Extract a frame from a short video and print the prompt to verify if a watermark is present.

Usage:
  python scripts/check_watermark.py <video.mp4>           # check specific video
  python scripts/check_watermark.py --latest              # use latest video in output/shorts/videos
  python scripts/check_watermark.py --latest --short-id votd_genesis_1_1  # latest for that short

Opens no GUI; writes a PNG frame and prints the path and the prompt to use for manual or
LLM-vision check (e.g. paste the prompt and image into Gemini to get Yes/No).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Project root = parent of scripts/
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from short_video.video_utils import (
    WATERMARK_CHECK_PROMPT,
    extract_frame_for_watermark_check,
    get_latest_video_path,
)


def main() -> int:
    p = argparse.ArgumentParser(description="Extract frame and print watermark-check prompt.")
    p.add_argument("video", nargs="?", help="Path to MP4 video")
    p.add_argument("--latest", action="store_true", help="Use latest video in output/shorts/videos")
    p.add_argument("--short-id", default=None, help="Short ID for --latest (e.g. votd_genesis_1_1)")
    p.add_argument("-o", "--output", type=Path, help="Output frame path (default: next to video)")
    args = p.parse_args()

    video_path: Path | None = None
    if args.latest:
        videos_dir = ROOT / "output" / "shorts" / "videos"
        if not videos_dir.exists():
            print("No output/shorts/videos directory found.", file=sys.stderr)
            return 1
        short_id = args.short_id
        if short_id:
            video_path = get_latest_video_path(videos_dir, short_id)
        else:
            candidates = list(videos_dir.glob("*.mp4"))
            if not candidates:
                print("No MP4 files in output/shorts/videos.", file=sys.stderr)
                return 1
            video_path = max(candidates, key=lambda p: p.stat().st_mtime)
    elif args.video:
        video_path = Path(args.video)
    else:
        p.print_help()
        return 0

    if not video_path or not video_path.exists():
        print(f"Video not found: {video_path}", file=sys.stderr)
        return 1

    out_path = args.output
    frame_path = extract_frame_for_watermark_check(video_path, output_path=out_path)
    if not frame_path:
        print("Failed to extract frame.", file=sys.stderr)
        return 1

    print("Frame saved for watermark check:")
    print(frame_path)
    print()
    print("Prompt to check if a watermark is present (use with this image in a vision model or manually):")
    print(WATERMARK_CHECK_PROMPT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
