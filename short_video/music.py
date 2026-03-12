"""Background music download and selection for shorts.

Downloads royalty-free CC0/CC-BY ambient music tracks and caches them
locally. Selects an appropriate track based on the short's emotional tone.

Music sources:
  - Incompetech (Kevin MacLeod) — CC BY 3.0
  - Pixabay Music — CC0 (Content License)

Attribution is embedded in the track metadata files.
"""

from __future__ import annotations

import json
import logging
import random
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Curated CC-BY / CC0 ambient tracks mapped to emotional tones.
# Each entry: (filename, download_url, attribution, tones)
CURATED_TRACKS: list[dict[str, Any]] = [
    {
        "filename": "ambient_calm_meditation.mp3",
        "url": "https://incompetech.com/music/royalty-free/mp3-royaltyfree/Organic%20Meditations%20Three.mp3",
        "attribution": "Organic Meditations Three by Kevin MacLeod (incompetech.com), CC BY 3.0",
        "tones": ["calming", "inspiration", "awe"],
    },
    {
        "filename": "ambient_ethereal.mp3",
        "url": "https://incompetech.com/music/royalty-free/mp3-royaltyfree/Ethereal%20Relaxation.mp3",
        "attribution": "Ethereal Relaxation by Kevin MacLeod (incompetech.com), CC BY 3.0",
        "tones": ["calming", "inspiration"],
    },
    {
        "filename": "ambient_mystery.mp3",
        "url": "https://incompetech.com/music/royalty-free/mp3-royaltyfree/Mystery%20Sax.mp3",
        "attribution": "Mystery Sax by Kevin MacLeod (incompetech.com), CC BY 3.0",
        "tones": ["curiosity", "surprise"],
    },
    {
        "filename": "ambient_dramatic.mp3",
        "url": "https://incompetech.com/music/royalty-free/mp3-royaltyfree/Impact%20Prelude.mp3",
        "attribution": "Impact Prelude by Kevin MacLeod (incompetech.com), CC BY 3.0",
        "tones": ["dramatic", "awe"],
    },
]

_TONE_FALLBACK_MAP: dict[str, str] = {
    "inspiration": "calming",
    "awe": "calming",
    "surprise": "curiosity",
    "dramatic": "calming",
}


def _download_track(url: str, out_path: Path) -> bool:
    """Download a music file. Returns True on success."""
    import requests

    try:
        logger.info("Downloading background music: %s", url)
        resp = requests.get(url, timeout=60, stream=True)
        resp.raise_for_status()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        size_kb = out_path.stat().st_size // 1024
        logger.info("Downloaded %s (%d KB)", out_path.name, size_kb)
        return True
    except Exception as e:
        logger.error("Failed to download music from %s: %s", url, e)
        if out_path.exists():
            out_path.unlink()
        return False


def _save_attribution(music_dir: Path, track: dict[str, Any]) -> None:
    attr_path = music_dir / "attribution.json"
    existing: list[dict[str, str]] = []
    if attr_path.exists():
        try:
            existing = json.loads(attr_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass

    entry = {"file": track["filename"], "attribution": track["attribution"]}
    if entry not in existing:
        existing.append(entry)
        attr_path.write_text(
            json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def ensure_track(tone: str, music_dir: Path) -> Path | None:
    """Ensure at least one track for the given tone is cached. Return its path."""
    music_dir.mkdir(parents=True, exist_ok=True)

    matching = [t for t in CURATED_TRACKS if tone in t["tones"]]
    if not matching:
        fallback_tone = _TONE_FALLBACK_MAP.get(tone, "calming")
        matching = [t for t in CURATED_TRACKS if fallback_tone in t["tones"]]
    if not matching:
        matching = CURATED_TRACKS[:1]

    for track in matching:
        local = music_dir / track["filename"]
        if local.exists() and local.stat().st_size > 1000:
            return local

    track = matching[0]
    local = music_dir / track["filename"]
    if _download_track(track["url"], local):
        _save_attribution(music_dir, track)
        return local

    return None


def select_track(tone: str, music_dir: Path) -> Path | None:
    """Select a background music track for the given emotional tone.

    Returns a cached local path, downloading if necessary.
    If multiple tracks match, picks one randomly for variety.
    """
    music_dir.mkdir(parents=True, exist_ok=True)

    matching = [t for t in CURATED_TRACKS if tone in t["tones"]]
    if not matching:
        fallback_tone = _TONE_FALLBACK_MAP.get(tone, "calming")
        matching = [t for t in CURATED_TRACKS if fallback_tone in t["tones"]]
    if not matching:
        matching = CURATED_TRACKS[:1]

    cached = [
        (t, music_dir / t["filename"])
        for t in matching
        if (music_dir / t["filename"]).exists()
        and (music_dir / t["filename"]).stat().st_size > 1000
    ]

    if cached:
        track, path = random.choice(cached)
        return path

    track = matching[0]
    local = music_dir / track["filename"]
    if _download_track(track["url"], local):
        _save_attribution(music_dir, track)
        return local

    return None
