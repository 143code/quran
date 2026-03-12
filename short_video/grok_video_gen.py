"""Grok Imagine video generation via Playwright browser automation.

Automates grok.com/imagine to animate images into video clips:
  1. Opens persistent Edge browser session (login cookies are preserved)
  2. Uploads a starting image via Attach -> Animate Image
  3. Pastes the description into the prompt field
  4. Clicks Make video to generate the described video
  5. Waits for the described video to complete on the /post/ page
  6. Downloads the resulting video to the project output directory

Video settings (6s, 480p, 9:16) are cached in the browser session
and do not need reconfiguration each run.
"""

from __future__ import annotations

import json
import logging
import os
import random
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import ShortsConfig

logger = logging.getLogger(__name__)

GROK_IMAGINE_URL = "https://grok.com/imagine"

_LOGIN_POLL_S = 3
_LOGIN_TIMEOUT_S = 300
_NAV_TIMEOUT_MS = 60_000  # 60s for page.goto/reload
# Use "load" not "networkidle" — Grok Imagine often never reaches networkidle (background requests)
_NAV_WAIT_UNTIL = "load"
_GEN_POLL_S = 5
_MAX_RETRIES = 3
FIRST_IMAGE_REGEN_MAX = 3


# ---------------------------------------------------------------------------
# Human-like timing helpers
# ---------------------------------------------------------------------------

def _human_delay(page, lo_ms: int = 400, hi_ms: int = 1200) -> None:
    """Wait a randomized amount — simulates natural pause between actions."""
    ms = random.randint(lo_ms, hi_ms)
    page.wait_for_timeout(ms)


def _human_pause(page) -> None:
    """Slightly longer pause — like a person reading or thinking."""
    _human_delay(page, 800, 2200)


def _human_settle(page) -> None:
    """Wait for the page to settle after navigation / major state change."""
    _human_delay(page, 1500, 3500)


def _human_move_and_click(page, locator, timeout: int = 5000) -> None:
    """Move to element area then click with slight random offset."""
    box = locator.bounding_box(timeout=timeout)
    if box:
        offset_x = random.randint(-3, 3)
        offset_y = random.randint(-2, 2)
        page.mouse.move(
            box["x"] + box["width"] / 2 + offset_x,
            box["y"] + box["height"] / 2 + offset_y,
        )
        _human_delay(page, 120, 350)
    locator.click(timeout=timeout)


def _clipboard_paste(page, text: str) -> None:
    """Copy text to clipboard and paste it — instant, like a human Ctrl+V."""
    page.evaluate(
        "(text) => navigator.clipboard.writeText(text)",
        text,
    )
    _human_delay(page, 200, 500)
    page.keyboard.press("Control+v")
    _human_delay(page, 300, 600)


# ---------------------------------------------------------------------------
# Last-frame extraction (for continuous visuals)
# ---------------------------------------------------------------------------

def extract_last_frame(video_path: Path, out_image_path: Path) -> Path:
    """Extract the last frame of a video as a PNG. Uses MoviePy."""
    from moviepy import VideoFileClip

    clip = VideoFileClip(str(video_path))
    try:
        last_t = max(0.0, clip.duration - 1.0 / clip.fps) if clip.fps else max(0.0, clip.duration - 0.04)
        frame = clip.get_frame(last_t)
        import imageio
        out_image_path.parent.mkdir(parents=True, exist_ok=True)
        imageio.imwrite(str(out_image_path), frame)
        return out_image_path
    finally:
        clip.close()


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

@dataclass
class GrokVideoMeta:
    short_id: str
    videos: list[dict[str, Any]] = field(default_factory=list)
    status: str = "pending"
    errors: list[str] = field(default_factory=list)
    moderated: bool = False


@dataclass
class GrokClipResult:
    """Structured result for a single Grok clip generation."""

    status: str  # generated | cached | timeout | moderated | error
    path: str | None = None
    error: str | None = None


class GrokModerationExhausted(Exception):
    """Raised when Grok moderation retries are exhausted or user chose SKIP; pipeline should exit."""

    def __init__(
        self,
        short_id: str,
        clip_index: int,
        rounds_attempted: int,
        user_skipped: bool = False,
    ) -> None:
        self.short_id = short_id
        self.clip_index = clip_index
        self.rounds_attempted = rounds_attempted
        self.user_skipped = user_skipped
        super().__init__(
            f"Grok moderation exhausted for {short_id} clip {clip_index} "
            f"after {rounds_attempted} rounds (user_skipped={user_skipped})"
        )


# ---------------------------------------------------------------------------
# Grok moderation helpers (Telegram + safer prompts)
# ---------------------------------------------------------------------------


def _build_safe_prompt_options(short_data: dict[str, Any], original_prompt: str) -> list[str]:
    """Return 2–3 safer prompt variants for Grok, deterministic only.

    All options are symbolic and family-friendly; we do not reuse the original
    literal scene text (e.g. serpent/Eve) to avoid moderation.
    """
    source_ref = (short_data.get("source_ref") or "").strip()
    scripture_hint = f" inspired by {source_ref}" if source_ref else ""

    options: list[str] = []

    # Option 1: symbolic scene from scripture context only (no original prompt text)
    options.append(
        "Symbolic 9:16 vertical scene" + scripture_hint +
        ", gentle and reverent, no characters or graphic content, soft lighting, "
        "family-friendly, suitable for all ages."
    )

    # Option 2: symbolic temptation / struggle
    options.append(
        "Symbolic illustration of temptation in a garden at dusk, silhouettes only, "
        "soft lighting, no visible faces or bodies, emphasizing hope and redemption."
    )

    # Option 3: abstract victory / hope
    options.append(
        "Abstract scene of light triumphing over darkness, subtle cross-shaped light "
        "in the sky, peaceful landscape below, no characters, reverent and uplifting."
    )

    deduped: list[str] = []
    seen: set[str] = set()
    for opt in options:
        key = opt.strip()
        if key and key not in seen:
            seen.add(key)
            deduped.append(key)
        if len(deduped) >= 3:
            break
    return deduped


def _send_grok_moderation_message(*args: Any, **kwargs: Any) -> None:  # deprecated, kept for backward-compat
    logger.debug("Deprecated _send_grok_moderation_message called; Grok moderation is now fully automatic.")


def _send_grok_moderation_exit_message(*args: Any, **kwargs: Any) -> None:  # deprecated, kept for backward-compat
    logger.debug("Deprecated _send_grok_moderation_exit_message called; Grok moderation is now fully automatic.")


def _poll_for_safe_prompt_or_skip(*args: Any, **kwargs: Any) -> tuple[str, str | None]:  # deprecated shim
    logger.debug("Deprecated _poll_for_safe_prompt_or_skip called; returning timeout.")
    return ("timeout", None)


# ---------------------------------------------------------------------------
# Browser lifecycle
# ---------------------------------------------------------------------------

def _get_browser_context(cfg: ShortsConfig):
    """Launch Edge with persistent context for session reuse."""
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    profile_dir = cfg.grok_browser_profile or (
        cfg.project_root / ".browser_data" / "grok_profile"
    )
    profile_dir.mkdir(parents=True, exist_ok=True)

    context = pw.chromium.launch_persistent_context(
        user_data_dir=str(profile_dir),
        headless=cfg.grok_headless,
        channel="msedge",
        viewport={"width": 1280, "height": 900},
        accept_downloads=True,
        args=["--disable-blink-features=AutomationControlled"],
    )
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    return pw, context


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

def _is_logged_in(page) -> bool:
    try:
        return page.get_by_role("link", name="Chat").is_visible(timeout=3000)
    except Exception:
        return False


def _ensure_logged_in(page) -> bool:
    page.goto(GROK_IMAGINE_URL, wait_until=_NAV_WAIT_UNTIL, timeout=_NAV_TIMEOUT_MS)
    _human_settle(page)

    if _is_logged_in(page):
        logger.info("Already logged in to Grok")
        return True

    logger.warning(
        "Not logged in. Please log in manually in the browser window. "
        "Waiting up to %ds...", _LOGIN_TIMEOUT_S,
    )
    deadline = time.time() + _LOGIN_TIMEOUT_S
    while time.time() < deadline:
        if _is_logged_in(page):
            logger.info("Login detected. Continuing...")
            return True
        time.sleep(_LOGIN_POLL_S)

    logger.error("Login timeout after %ds", _LOGIN_TIMEOUT_S)
    return False


# ---------------------------------------------------------------------------
# Step 1: Navigate to Imagine page
# ---------------------------------------------------------------------------

def _navigate_to_imagine(page) -> None:
    """Go to grok.com/imagine and wait for the page to be ready."""
    if "/imagine" in (page.url or "") and "/post/" not in (page.url or ""):
        page.reload(wait_until=_NAV_WAIT_UNTIL, timeout=_NAV_TIMEOUT_MS)
    else:
        page.goto(GROK_IMAGINE_URL, wait_until=_NAV_WAIT_UNTIL, timeout=_NAV_TIMEOUT_MS)

    _human_settle(page)
    page.get_by_role("heading", name="Imagine").wait_for(
        state="visible", timeout=10000,
    )
    _human_delay(page, 600, 1500)


# ---------------------------------------------------------------------------
# Step 2: Upload image via Attach → Animate Image
# ---------------------------------------------------------------------------

def _upload_image(page, image_path: Path) -> None:
    """Click Attach → Animate Image → select file."""
    attach_btn = page.get_by_role("button", name="Attach")
    attach_btn.wait_for(state="visible", timeout=10000)
    _human_move_and_click(page, attach_btn)
    _human_delay(page, 600, 1200)

    animate_item = page.get_by_role("menuitem", name="Animate Image")
    animate_item.wait_for(state="visible", timeout=5000)
    _human_delay(page, 300, 700)

    with page.expect_file_chooser(timeout=10000) as fc_info:
        _human_move_and_click(page, animate_item)

    file_chooser = fc_info.value
    file_chooser.set_files(str(image_path))

    _human_settle(page)
    logger.info("Uploaded image: %s", image_path.name)


# ---------------------------------------------------------------------------
# Step 3: Paste description into prompt field
# ---------------------------------------------------------------------------

def _paste_description(page, description: str) -> None:
    """Focus the prompt area and paste the description via clipboard."""
    selectors = [
        'div[contenteditable="true"]',
        'div[role="textbox"]',
        '[data-placeholder="Type to imagine"]',
        'p[data-placeholder]',
    ]

    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=2000):
                _human_move_and_click(page, loc, timeout=3000)
                _human_delay(page, 300, 600)
                # Select all existing text and replace with paste
                page.keyboard.press("Control+a")
                _human_delay(page, 150, 350)
                _clipboard_paste(page, description)
                _human_pause(page)
                logger.info("Pasted description: %.80s...", description)
                return
        except Exception:
            continue

    # Fallback: Tab into the prompt area
    logger.info("Using Tab fallback to focus prompt")
    page.keyboard.press("Tab")
    _human_delay(page, 400, 800)
    page.keyboard.press("Control+a")
    _human_delay(page, 150, 350)
    _clipboard_paste(page, description)
    _human_pause(page)
    logger.info("Pasted description (Tab fallback): %.80s...", description)


# ---------------------------------------------------------------------------
# Step 5: Click Make video / Submit
# ---------------------------------------------------------------------------

def _click_submit(page) -> None:
    """Click the submit button with a natural hover-then-click."""
    for name in ("Make video", "Submit", "Generate"):
        try:
            btn = page.get_by_role("button", name=name)
            if btn.is_visible(timeout=2000):
                _human_delay(page, 400, 900)
                _human_move_and_click(page, btn, timeout=5000)
                logger.info("Clicked '%s'", name)
                return
        except Exception:
            continue

    logger.info("No named submit button found, pressing Enter")
    _human_delay(page, 300, 600)
    page.keyboard.press("Enter")


# ---------------------------------------------------------------------------
# Step 6: Wait for generation to complete
# ---------------------------------------------------------------------------

def _wait_for_generation(page, timeout_s: int) -> str:
    """Poll until the video is ready on the /post/ page (or equivalent).

    Returns a status string:
      - "ok": video ready for download
      - "timeout": generation did not finish before timeout_s
      - "moderated": UI indicates the content is being reviewed / moderated

    This function is intentionally chatty: it logs periodic heartbeats so
    callers can see what state Grok is in while we wait.
    """
    _human_settle(page)

    deadline = time.time() + timeout_s
    start = time.time()
    iteration = 0
    while time.time() < deadline:
        iteration += 1
        try:
            url = page.url or ""
            on_post = "/post/" in url

            # Detect presence of a <video> element with a src as an additional
            # signal that a playable video is available, even if URL or
            # buttons differ slightly.
            video_el = page.locator("video")
            has_video = video_el.count() > 0
            video_src = ""
            if has_video:
                try:
                    video_src = video_el.first.get_attribute("src") or ""
                except Exception:
                    video_src = ""

            has_generating = page.locator("text=Generating").count() > 0

            # Detect moderation / review banners. These strings may evolve,
            # so we keep the checks broad and log what we find.
            moderation_signals = [
                "being reviewed",
                "under review",
                "violates our guidelines",
                "violates the guidelines",
                "content is being reviewed",
                "content is under review",
                "moderated",
            ]
            is_moderated = False
            moderation_text = ""
            try:
                for text in moderation_signals:
                    loc = page.locator(f"text={text}")
                    if loc.count() > 0:
                        is_moderated = True
                        try:
                            moderation_text = loc.first.inner_text() or text
                        except Exception:
                            moderation_text = text
                        break
            except Exception:
                is_moderated = False

            # Broaden button detection beyond strict role/name matches.
            download_button_candidates = [
                ("role", "Download"),
                ("role", "Pause"),
            ]
            download_btn_count = 0
            for kind, name in download_button_candidates:
                try:
                    if kind == "role":
                        btn = page.get_by_role("button", name=name)
                    else:
                        btn = page.locator(name)
                    download_btn_count += btn.count()
                except Exception:
                    continue

            # Heartbeat every few iterations so logs show progress.
            if iteration % 3 == 1:
                elapsed = int(time.time() - start)
                logger.info(
                    "Waiting for Grok video: url=%s, on_post=%s, has_video=%s, "
                    "has_generating=%s, download_btns=%d, moderated=%s, elapsed=%ds",
                    url,
                    on_post,
                    has_video,
                    has_generating,
                    download_btn_count,
                    is_moderated,
                    elapsed,
                )

            # If the UI clearly shows that the content is being moderated /
            # reviewed, bail out early so callers can handle this explicitly.
            if is_moderated:
                logger.warning(
                    "Grok indicates content is being moderated/reviewed "
                    "(url=%s, text=%s)",
                    url,
                    moderation_text,
                )
                return "moderated"

            # If we are not yet on a post-like page and there is no video
            # element, keep waiting for navigation/generation to start.
            if not on_post and not (has_video and video_src):
                time.sleep(_GEN_POLL_S + random.uniform(0, 2))
                continue

            # While the UI still shows a "Generating" marker, keep waiting.
            if has_generating:
                time.sleep(_GEN_POLL_S + random.uniform(0, 2))
                continue

            # Success conditions:
            # 1) A Download/Pause button is visible (preferred), OR
            # 2) A <video> element with a non-empty src is present.
            if download_btn_count > 0 or (has_video and video_src):
                _human_pause(page)
                logger.info(
                    "Video generation complete (url=%s, has_video=%s, download_btns=%d)",
                    url,
                    has_video,
                    download_btn_count,
                )
                return "ok"
        except Exception:
            pass
        time.sleep(_GEN_POLL_S + random.uniform(0, 2))

    final_url = ""
    has_generating = False
    has_video = False
    try:
        final_url = page.url or ""
        has_generating = page.locator("text=Generating").count() > 0
        has_video = page.locator("video").count() > 0
    except Exception:
        pass
    logger.error(
        "Video generation timed out after %ds (url=%s, has_generating=%s, has_video=%s)",
        timeout_s,
        final_url,
        has_generating,
        has_video,
    )
    return "timeout"


# ---------------------------------------------------------------------------
# Step 7: Download video
# ---------------------------------------------------------------------------

def _is_valid_mp4(path: Path) -> bool:
    """Return True if the file is a readable MP4 (e.g. has moov atom, valid duration).
    Uses FFprobe first; falls back to MoviePy if FFprobe is unavailable.
    """
    if not path.exists() or path.stat().st_size < 1000:
        logger.warning(
            "MP4 validation failed: file missing or too small (%d bytes): %s",
            path.stat().st_size if path.exists() else 0,
            path,
        )
        return False
    # Prefer FFprobe: fast, no Python decode
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            logger.warning(
                "MP4 validation via ffprobe failed (code=%d, path=%s, stderr=%s)",
                result.returncode,
                path,
                (result.stderr or "").strip(),
            )
            return False
        out = (result.stdout or "").strip()
        if not out:
            logger.warning("MP4 validation via ffprobe returned empty duration for %s", path)
            return False
        float(out)  # must be a number
        return True
    except (FileNotFoundError, ValueError, subprocess.TimeoutExpired, OSError):
        logger.warning("MP4 validation via ffprobe unavailable or failed for %s", path)
    # Fallback: open with MoviePy (catches same errors as extract_last_frame)
    try:
        from moviepy import VideoFileClip

        clip = VideoFileClip(str(path))
        try:
            _ = clip.duration
            return True
        finally:
            clip.close()
    except Exception as e:
        logger.warning("MP4 validation via MoviePy failed for %s: %s", path, e)
        return False


def _download_video(page, out_path: Path) -> Path | None:
    """Download the generated video from the post page."""
    out_path.parent.mkdir(parents=True, exist_ok=True)

    download_btn = page.get_by_role("button", name="Download")
    if download_btn.count() > 0:
        try:
            _human_delay(page, 500, 1200)
            with page.expect_download(timeout=30000) as dl_info:
                _human_move_and_click(page, download_btn, timeout=5000)
            download = dl_info.value
            download.save_as(str(out_path))
            size = out_path.stat().st_size if out_path.exists() else 0
            if out_path.exists() and size > 1000:
                logger.info("Downloaded video via button: %s (%d bytes)", out_path, size)
                return out_path
            logger.warning(
                "Download via button produced file too small (%d bytes), trying video src fallback: %s",
                size,
                out_path,
            )
        except Exception as e:
            logger.warning("Download button failed: %s — trying video src fallback", e)

    # Fallback: grab <video> src and fetch directly
    try:
        video_el = page.locator("video")
        if video_el.count() > 0:
            src = video_el.first.get_attribute("src", timeout=5000)
            if src:
                original_src = src
                if src.startswith("/"):
                    src = "https://grok.com" + src
                resp = page.request.get(src)
                body = resp.body()
                out_path.write_bytes(body)
                size = out_path.stat().st_size if out_path.exists() else 0
                logger.info(
                    "Attempted download via video src (original_src=%s, resolved_src=%s, size=%d bytes)",
                    original_src,
                    src,
                    size,
                )
                if size > 1000:
                    logger.info("Downloaded via video src: %s (%d bytes)", out_path, size)
                    return out_path
                logger.warning(
                    "Video src download too small (%d bytes) for %s",
                    size,
                    out_path,
                )
    except Exception as e:
        logger.error("Video src fallback failed: %s", e)

    return None


# ---------------------------------------------------------------------------
# Single video: full flow
# ---------------------------------------------------------------------------

def generate_grok_video(
    *,
    page,
    image_path: Path,
    description: str,
    out_path: Path,
    timeout_s: int = 300,
) -> GrokClipResult:
    """Generate a single animated video from an image.

    Flow (matches the manual workflow):
      1. Navigate to /imagine
      2. Upload image via Attach -> Animate Image
      3. Paste description into the prompt field
      4. Click Make video to generate with description
      5. Wait for described video on /post/ page
      6. Download
    """
    _navigate_to_imagine(page)
    _upload_image(page, image_path)
    _human_pause(page)
    _paste_description(page, description)
    _human_pause(page)
    _click_submit(page)

    gen_status = _wait_for_generation(page, timeout_s)
    if gen_status == "timeout":
        logger.error(
            "Grok generation did not complete within timeout (image=%s, out=%s)",
            image_path,
            out_path,
        )
        return GrokClipResult(status="timeout", path=None, error="generation timeout")
    if gen_status == "moderated":
        logger.warning(
            "Grok indicates content is being moderated (image=%s, out=%s)",
            image_path,
            out_path,
        )
        return GrokClipResult(status="moderated", path=None, error="content moderated")

    result_path = _download_video(page, out_path)
    if result_path is None:
        logger.error(
            "Grok generation failed: could not download video (image=%s, out=%s)",
            image_path,
            out_path,
        )
        return GrokClipResult(status="error", path=None, error="download failed")
    if not _is_valid_mp4(result_path):
        logger.warning(
            "Downloaded file invalid (truncated/corrupt), will retry: %s",
            result_path,
        )
        result_path.unlink(missing_ok=True)
        return GrokClipResult(status="error", path=None, error="invalid mp4")
    return GrokClipResult(status="generated", path=str(result_path), error=None)


# ---------------------------------------------------------------------------
# Batch orchestration
# ---------------------------------------------------------------------------

def _read_manifest(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_assets_meta(assets_dir: Path, short_id: str) -> dict[str, Any] | None:
    meta_path = assets_dir / short_id / "assets_meta.json"
    if not meta_path.exists():
        return None
    return json.loads(meta_path.read_text(encoding="utf-8"))


def _is_cached(grok_dir: Path, expected_count: int) -> bool:
    meta_path = grok_dir / "grok_meta.json"
    if not meta_path.exists():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False
    if meta.get("status") != "generated":
        return False
    existing = [v for v in meta.get("videos", []) if Path(v.get("path", "")).exists()]
    return len(existing) >= expected_count


def _write_grok_meta(grok_dir: Path, meta: GrokVideoMeta) -> None:
    (grok_dir / "grok_meta.json").write_text(
        json.dumps(asdict(meta), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _find_next_incomplete_short(
    shorts: dict[str, Any],
    assets_dir: Path,
    grok_videos_dir: Path,
    force: bool,
    limit: int,
    cfg: ShortsConfig,
) -> tuple[str, dict[str, Any], list[Path], int] | None:
    """Return the first short that still needs Grok videos, or None.

    Returns (sid, short_data, image_paths, expected_video_count).
    In continuous mode expected_video_count = len(visual_prompts); else len(image_paths).
    """
    for sid, short_data in shorts.items():
        assets_meta_path = assets_dir / sid / "assets_meta.json"
        if not assets_meta_path.exists():
            continue

        try:
            assets_meta = json.loads(assets_meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue

        image_paths = [
            Path(p) for p in assets_meta.get("image_paths", [])
            if Path(p).exists()
        ]
        if not image_paths:
            continue

        visual_prompts = short_data.get("visual_prompts", [])
        continuous = cfg.continuous_visuals
        if continuous:
            expected_count = len(visual_prompts)
        else:
            expected_count = len(image_paths)
            if limit > 0:
                image_paths = image_paths[:limit]
                expected_count = min(expected_count, limit)

        short_grok_dir = grok_videos_dir / sid
        if not force and _is_cached(short_grok_dir, expected_count):
            continue

        return sid, short_data, image_paths, expected_count

    return None


def run_grok_video_generation(
    *,
    cfg: ShortsConfig,
    manifest_path: Path | None = None,
    force: bool = False,
    duration: str = "6s",
    resolution: str = "480p",
    aspect_ratio: str = "9:16",
    limit: int = 0,
) -> list[GrokVideoMeta]:
    """Generate Grok animated videos for **one** short at a time.

    Picks the first short in the manifest that isn't fully generated,
    creates its videos (skipping any already-downloaded clips), then stops.
    Run again to process the next short.

    Args:
        limit: max videos per short (0 = all images).
    """
    mpath = manifest_path or (cfg.out_dir / "shorts_manifest.json")
    manifest = _read_manifest(mpath)
    shorts = manifest.get("shorts", {})

    assets_dir = cfg.out_dir / "assets"
    grok_videos_dir = cfg.out_dir / "grok_videos"
    grok_videos_dir.mkdir(parents=True, exist_ok=True)

    target = _find_next_incomplete_short(
        shorts, assets_dir, grok_videos_dir, force, limit, cfg,
    )
    if target is None:
        logger.info("All shorts with assets already have Grok videos. Nothing to do.")
        return []

    sid, short_data, image_paths, expected_video_count = target
    total_with_assets = sum(
        1 for s in shorts
        if (assets_dir / s / "assets_meta.json").exists()
    )
    def _expected_for_short(s_id: str) -> int:
        d = shorts.get(s_id, {})
        if cfg.continuous_visuals:
            return len(d.get("visual_prompts", []))
        am = assets_dir / s_id / "assets_meta.json"
        if not am.exists():
            return 0
        try:
            return len([p for p in json.loads(am.read_text(encoding="utf-8")).get("image_paths", []) if Path(p).exists()])
        except (json.JSONDecodeError, OSError):
            return 0
    completed = sum(
        1 for s in shorts
        if (assets_dir / s / "assets_meta.json").exists()
        and _is_cached(grok_videos_dir / s, _expected_for_short(s))
    )
    logger.info(
        "Progress: %d/%d shorts done. Now processing: %s (%d clips)",
        completed, total_with_assets, sid, expected_video_count,
    )

    pw, context = _get_browser_context(cfg)
    page = context.pages[0] if context.pages else context.new_page()

    results: list[GrokVideoMeta] = []

    try:
        if not _ensure_logged_in(page):
            logger.error("Cannot proceed without login")
            return results

        visual_prompts = short_data.get("visual_prompts", [])
        short_grok_dir = grok_videos_dir / sid
        short_grok_dir.mkdir(parents=True, exist_ok=True)
        meta = GrokVideoMeta(short_id=sid)
        continuous = cfg.continuous_visuals

        for img_idx in range(expected_video_count):
            vp = visual_prompts[img_idx] if img_idx < len(visual_prompts) else {}
            description = vp.get("description", "")
            if not description:
                logger.warning("  No description for clip %d, skipping", img_idx)
                continue

            out_path = short_grok_dir / f"video_{img_idx}.mp4"

            if not force and out_path.exists() and out_path.stat().st_size > 1000:
                if _is_valid_mp4(out_path):
                    logger.info("  Video %d already exists, skipping: %s", img_idx, out_path.name)
                    source_img = str(image_paths[0]) if img_idx == 0 else str(short_grok_dir / f"frame_{img_idx}_start.png")
                    meta.videos.append({
                        "index": img_idx,
                        "source_image": source_img,
                        "description": description,
                        "path": str(out_path),
                        "status": "cached",
                    })
                    continue
                logger.warning("  Cached video %s invalid, regenerating", out_path.name)
                out_path.unlink(missing_ok=True)

            # Resolve source image: clip 0 = first asset image; clip i >= 1 = last frame of video_{i-1}
            if img_idx == 0:
                source_image_path = image_paths[0]
            else:
                prev_video = short_grok_dir / f"video_{img_idx - 1}.mp4"
                if not prev_video.exists() or prev_video.stat().st_size < 1000:
                    meta.errors.append(f"video_{img_idx}: missing or invalid previous video {prev_video.name}")
                    logger.error("  Clip %d: cannot extract frame from %s", img_idx, prev_video.name)
                    continue
                source_image_path = short_grok_dir / f"frame_{img_idx}_start.png"
                try:
                    extract_last_frame(prev_video, source_image_path)
                except Exception as e:
                    meta.errors.append(f"video_{img_idx}: extract_last_frame: {e!r}")
                    logger.error("  Clip %d: failed to extract last frame: %s", img_idx, e)
                    continue

            logger.info(
                "  [%d/%d] Generating video from %s",
                img_idx + 1,
                expected_video_count,
                source_image_path.name,
            )
            logger.info("  Description: %.100s...", description)

            last_result: GrokClipResult | None = None
            moderated_prompt_used: str | None = None
            safe_retry_attempted = False
            moderation_rounds_done = 0
            max_attempts_per_clip = getattr(cfg, "max_grok_attempts_per_clip", 10)
            attempts_used = 0

            # First, try with the original description and standard retries.
            for attempt in range(1, _MAX_RETRIES + 1):
                if attempts_used >= max_attempts_per_clip:
                    break
                attempts_used += 1
                try:
                    last_result = generate_grok_video(
                        page=page,
                        image_path=source_image_path,
                        description=description,
                        out_path=out_path,
                        timeout_s=cfg.grok_timeout_per_video_s,
                    )
                except Exception as e:
                    last_result = GrokClipResult(
                        status="error",
                        path=None,
                        error=f"exception: {e!r}",
                    )
                    logger.warning(
                        "  Attempt %d for clip %d failed with exception: %s",
                        attempt,
                        img_idx,
                        e,
                    )
                    if attempt < _MAX_RETRIES and attempts_used < max_attempts_per_clip:
                        _human_settle(page)
                    continue

                if last_result.status == "generated":
                    break
                if last_result.status == "moderated":
                    logger.warning(
                        "  Clip %d: Grok moderated content on attempt %d.",
                        img_idx,
                        attempt,
                    )
                    moderated_prompt_used = description
                    break
                logger.warning(
                    "  Attempt %d for clip %d returned status=%s error=%s",
                    attempt,
                    img_idx,
                    last_result.status,
                    last_result.error,
                )
                if attempt < _MAX_RETRIES and attempts_used < max_attempts_per_clip:
                    _human_settle(page)

            # Multi-round moderation loop: up to grok_moderation_max_rounds (default 7) with different prompts
            # plus a first-image regeneration phase for clip 0 and a single LLM-based regeneration pass,
            # all under a hard attempt cap.
            if last_result and last_result.status == "moderated":
                from .regeneration import regenerate_first_image_for_short, regenerate_short_for_grok

                meta.moderated = True
                max_rounds = getattr(cfg, "grok_moderation_max_rounds", 7)
                original_prompt = moderated_prompt_used or description
                options = _build_safe_prompt_options(short_data, original_prompt)

                # 1) Try built-in safer prompts (non-interactive).
                for opt in options:
                    if attempts_used >= max_attempts_per_clip:
                        logger.error(
                            "Grok attempt cap reached for %s clip %d (attempts=%d, max=%d)",
                            sid,
                            img_idx,
                            attempts_used,
                            max_attempts_per_clip,
                        )
                        raise GrokModerationExhausted(sid, img_idx, attempts_used, user_skipped=False)

                    safe_retry_attempted = True
                    moderation_rounds_done += 1
                    attempts_used += 1
                    logger.info(
                        "  Clip %d: retry with safer built-in prompt (%d/%d).",
                        img_idx,
                        moderation_rounds_done,
                        max_rounds,
                    )
                    try:
                        last_result = generate_grok_video(
                            page=page,
                            image_path=source_image_path,
                            description=opt,
                            out_path=out_path,
                            timeout_s=cfg.grok_timeout_per_video_s,
                        )
                    except Exception as e:
                        last_result = GrokClipResult(
                            status="error",
                            path=None,
                            error=f"exception on safe retry: {e!r}",
                        )
                        logger.warning(
                            "  Safe retry for clip %d failed with exception: %s",
                            img_idx,
                            e,
                        )
                    if last_result.status == "generated":
                        description = opt
                        break
                    if last_result.status != "moderated":
                        break
                    if moderation_rounds_done >= max_rounds:
                        break

                # 2) If still moderated on the first clip after options, try regenerating only the first image
                # up to FIRST_IMAGE_REGEN_MAX times (image-only, narration unchanged).
                if last_result and last_result.status == "moderated" and img_idx == 0:
                    first_image_regen_count = 0
                    while (
                        last_result
                        and last_result.status == "moderated"
                        and first_image_regen_count < FIRST_IMAGE_REGEN_MAX
                        and attempts_used < max_attempts_per_clip
                    ):
                        logger.info(
                            "Clip 0 for %s still moderated after safer prompts. "
                            "Regenerating first image (attempt %d/%d).",
                            sid,
                            first_image_regen_count + 1,
                            FIRST_IMAGE_REGEN_MAX,
                        )
                        new_img = regenerate_first_image_for_short(
                            short_id=sid,
                            cfg=cfg,
                            manifest_path=mpath,
                        )
                        if not new_img:
                            logger.warning(
                                "First-image regeneration for %s returned no image; "
                                "skipping further first-image retries.",
                                sid,
                            )
                            break
                        source_image_path = Path(new_img)
                        first_image_regen_count += 1
                        attempts_used += 1
                        try:
                            last_result = generate_grok_video(
                                page=page,
                                image_path=source_image_path,
                                description=description,
                                out_path=out_path,
                                timeout_s=cfg.grok_timeout_per_video_s,
                            )
                        except Exception as e:
                            last_result = GrokClipResult(
                                status="error",
                                path=None,
                                error=f"exception after first-image regeneration: {e!r}",
                            )
                            logger.warning(
                                "  First-image regeneration retry for clip %d failed with exception: %s",
                                img_idx,
                                e,
                            )
                            break
                        if last_result.status == "generated":
                            break
                        if last_result.status != "moderated":
                            break

                # 3) If still moderated after options (and first-image regeneration for clip 0), regenerate the
                # short via LLM and try once more.
                if last_result and last_result.status == "moderated":
                    if attempts_used >= max_attempts_per_clip:
                        logger.error(
                            "Grok attempt cap reached for %s clip %d (attempts=%d, max=%d)",
                            sid,
                            img_idx,
                            attempts_used,
                            max_attempts_per_clip,
                        )
                        raise GrokModerationExhausted(sid, img_idx, attempts_used, user_skipped=False)

                    logger.info(
                        "Clip %d for %s still moderated after safer prompts%s. "
                        "Regenerating script + visuals via LLM for Grok.",
                        img_idx,
                        sid,
                        " and first-image regeneration" if img_idx == 0 else "",
                    )
                    short_data = regenerate_short_for_grok(
                        short_id=sid,
                        cfg=cfg,
                        manifest_path=mpath,
                    )
                    manifest = _read_manifest(mpath)
                    shorts = manifest.get("shorts", {}) or {}
                    visual_prompts = short_data.get("visual_prompts", []) or []
                    if img_idx >= len(visual_prompts):
                        logger.error(
                            "Regenerated short %s has only %d visual prompts; "
                            "cannot regenerate Grok clip %d.",
                            sid,
                            len(visual_prompts),
                            img_idx,
                        )
                        raise GrokModerationExhausted(sid, img_idx, attempts_used, user_skipped=False)

                    new_desc = visual_prompts[img_idx].get("description", "") or ""
                    if not new_desc:
                        logger.error(
                            "Regenerated short %s visual prompt %d is empty; cannot retry Grok.",
                            sid,
                            img_idx,
                        )
                        raise GrokModerationExhausted(sid, img_idx, attempts_used, user_skipped=False)

                    attempts_used += 1
                    moderation_rounds_done += 1
                    try:
                        last_result = generate_grok_video(
                            page=page,
                            image_path=source_image_path,
                            description=new_desc,
                            out_path=out_path,
                            timeout_s=cfg.grok_timeout_per_video_s,
                        )
                    except Exception as e:
                        last_result = GrokClipResult(
                            status="error",
                            path=None,
                            error=f"exception after regeneration: {e!r}",
                        )
                        logger.warning(
                            "  Regenerated retry for clip %d failed with exception: %s",
                            img_idx,
                            e,
                        )

                    if not (last_result and last_result.status == "generated"):
                        raise GrokModerationExhausted(sid, img_idx, attempts_used, user_skipped=False)

            # Record final outcome for this clip.
            clip_record: dict[str, Any] = {
                "index": img_idx,
                "source_image": str(source_image_path),
                "description": description,
                "path": last_result.path if last_result else None,
                "status": last_result.status if last_result else "error",
            }
            if safe_retry_attempted:
                clip_record["safe_retry_attempted"] = True
            if moderation_rounds_done > 0:
                clip_record["moderation_rounds"] = moderation_rounds_done
            if last_result and last_result.error:
                clip_record["error"] = last_result.error

            if last_result and last_result.status == "generated" and last_result.path:
                meta.videos.append(clip_record)
            else:
                status = last_result.status if last_result else "error"
                err_msg = (
                    last_result.error
                    if last_result and last_result.error
                    else "generation/download failed"
                )
                meta.errors.append(f"video_{img_idx}: {status}: {err_msg}")
                logger.error(
                    "  Video %d failed with status=%s error=%s",
                    img_idx,
                    status,
                    err_msg,
                )
                meta.videos.append(clip_record)

            # Persist metadata after each clip so partial runs are inspectable.
            _write_grok_meta(short_grok_dir, meta)

        # Derive overall status from per-clip statuses.
        any_generated = any(
            v.get("status") in {"generated", "cached"} for v in meta.videos
        )
        any_errors = any(
            v.get("status") in {"error", "timeout"} for v in meta.videos
        ) or bool(meta.errors)
        any_moderated = any(v.get("status") == "moderated" for v in meta.videos)
        if any_generated and not (any_errors or any_moderated):
            meta.status = "generated"
        elif any_generated:
            meta.status = "partial"
        elif any_moderated:
            meta.status = "moderated"
        else:
            meta.status = "error"
        _write_grok_meta(short_grok_dir, meta)
        results.append(meta)

    finally:
        context.close()
        pw.stop()

    summary_path = grok_videos_dir / "grok_generation_summary.json"
    first_meta = results[0] if results else None
    videos = first_meta.videos if first_meta else []
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "short_processed": sid,
        "status": first_meta.status if first_meta else "none",
        "videos_generated": sum(1 for v in videos if v.get("status") == "generated"),
        "videos_cached": sum(1 for v in videos if v.get("status") == "cached"),
        "videos_moderated": sum(1 for v in videos if v.get("status") == "moderated"),
        "videos_failed": sum(1 for v in videos if v.get("status") == "error"),
        "videos_timed_out": sum(1 for v in videos if v.get("status") == "timeout"),
        "problem_clips": [
            {
                "index": v.get("index"),
                "status": v.get("status"),
                "error": v.get("error"),
            }
            for v in videos
            if v.get("status") in {"error", "timeout", "moderated"}
        ],
    }
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    logger.info("Done with %s. Run again to process the next short.", sid)
    return results
