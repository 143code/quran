"""Shared helpers for resolving short video file paths and FFmpeg-based processing."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path


def get_video_dimensions(video_path: Path) -> tuple[int, int] | None:
    """Return (width, height) from video via ffprobe, or None on failure."""
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0 or not result.stdout:
            return None
        parts = result.stdout.strip().split(",")
        if len(parts) != 2:
            return None
        return int(parts[0]), int(parts[1])
    except (FileNotFoundError, ValueError, subprocess.TimeoutExpired, OSError):
        return None


def default_watermark_region(width: int, height: int) -> tuple[int, int, int, int]:
    """Default bottom-right rectangle for 9:16 vertical (e.g. Grok logo)."""
    # 10px from right/bottom, 90x40 box; clamp to frame
    w, h = 90, 40
    x = max(0, width - w - 10)
    y = max(0, height - h - 10)
    return (x, y, w, h)


def remove_watermark_ffmpeg(
    input_path: Path,
    region: tuple[int, int, int, int],
    output_path: Path | None = None,
) -> Path | None:
    """Run FFmpeg delogo on the video; return path to cleaned file or None on failure.

    If output_path is None, writes to a temp file and returns that path (caller must delete).
    """
    x, y, w, h = region
    out = output_path
    if out is None:
        fd, out_str = tempfile.mkstemp(suffix=".mp4", prefix="grok_delogo_")
        os.close(fd)
        out = Path(out_str)
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(input_path),
                "-vf",
                f"delogo=x={x}:y={y}:w={w}:h={h}",
                "-c:a",
                "copy",
                str(out),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0 or not out.exists() or out.stat().st_size < 1000:
            if out != output_path and out.exists():
                out.unlink(missing_ok=True)
            return None
        return out
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        if out != output_path and out.exists():
            out.unlink(missing_ok=True)
        return None


# Prompt for manual or LLM-vision check: does the frame still show a watermark?
WATERMARK_CHECK_PROMPT = (
    "Does this image show a logo, watermark, or branding (e.g. text or logo in a corner)? "
    "Answer only: Yes or No."
)


def extract_frame_for_watermark_check(
    video_path: Path,
    output_path: Path | None = None,
    time_s: float = 1.0,
) -> Path | None:
    """Extract a single frame from the video for watermark verification.

    Returns the path to the saved frame image, or None on failure.
    Use WATERMARK_CHECK_PROMPT with the frame for manual or vision-API check.
    """
    try:
        from moviepy import VideoFileClip

        clip = VideoFileClip(str(video_path))
        try:
            if time_s >= clip.duration:
                time_s = max(0.0, clip.duration - 0.04)
            frame = clip.get_frame(time_s)
            try:
                import imageio
            except ImportError:
                return None
            out = output_path or (video_path.parent / f"{video_path.stem}_watermark_check.png")
            out.parent.mkdir(parents=True, exist_ok=True)
            imageio.imwrite(str(out), frame)
            return out
        finally:
            clip.close()
    except Exception:
        return None


def _slugify_short_details(details: str) -> str:
    """Convert arbitrary short description into a safe folder slug."""
    if not details:
        return "short"
    slug = re.sub(r"[^A-Za-z0-9]+", "_", details).strip("_")
    return slug or "short"


def get_short_output_dir(
    base_output_dir: Path,
    short_details: str,
    now: datetime | None = None,
) -> Path:
    """Create and return a per-short output directory under base_output_dir.

    Folder name pattern: minute_HH_dd_mm_Short_Details
    Example: minute_14_10_03_Quran1_DayOfRevenge

    - `minute` is a literal prefix indicating a short format.
    - `HH` is the hour (24h) at creation time.
    - `dd` is the day of month.
    - `mm` is the month number.
    - `Short_Details` is a slugified version of the provided description.

    The base_output_dir is created if needed. If the computed per-short
    directory already exists, a FileExistsError is raised to signal a collision.
    """
    details = (short_details or "").strip()
    if not details:
        raise ValueError("short_details must be a non-empty string")

    ts = now or datetime.now()
    slug = _slugify_short_details(details)
    folder_name = f"minute_{ts.strftime('%H_%d_%m')}_{slug}"

    root = base_output_dir
    root.mkdir(parents=True, exist_ok=True)

    out_dir = root / folder_name
    # Fail fast on unexpected collision; caller can catch this if needed.
    out_dir.mkdir(parents=False, exist_ok=False)
    return out_dir


def get_latest_video_path(videos_dir: Path, short_id: str) -> Path | None:
    """Return the path to the most recently modified MP4 for this short_id, or None."""
    candidates = list(videos_dir.glob(f"{short_id}*.mp4"))
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)
