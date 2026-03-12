"""Open Grok Imagine in a browser. Log in manually; session is saved to the profile.

A browser opens to https://grok.com/imagine. Log in yourself.
When done, press Enter in the terminal to close and save the session.
Then run the shorts pipeline.

Usage:
    python scripts/grok_login.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from short_video.config import default_config
from short_video.grok_video_gen import GROK_IMAGINE_URL, _get_browser_context


def main() -> None:
    cfg = default_config(project_root=ROOT)
    profile = cfg.grok_browser_profile or (ROOT / ".browser_data" / "grok_profile")
    print(f"Profile: {profile}")
    print(f"Opening {GROK_IMAGINE_URL}")
    print("Log in manually. Press Enter when done to save the session.\n")

    pw, context = _get_browser_context(cfg)
    try:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(GROK_IMAGINE_URL, wait_until="load", timeout=60_000)
        input("Press Enter when logged in to close and save session...")
    finally:
        context.close()
        pw.stop()
    print("Session saved. Run: python -m short_video.run_shorts --outdir shorts_quran_dukhan_day_of_revenge --use-local-segments --grok-videos --render")
