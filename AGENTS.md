# Agent Guide (Cursor) — Quran Long Video Generation System

## What this repo is

This repository is building a **cloud-first, agent-driven Python pipeline** that turns Quran text (surahs/ayahs) into **high-quality audio-visual videos**.

Today, the repo contains **Module 1** (segmentation) and the **Short video** pipeline that outputs YouTube Shorts from Quran segments.

## North-star objective

Create a deterministic workflow:
1. **Text → Scenes JSON** (Module 1)
2. **Scenes JSON → Audio + Visual assets** (Module 2)
3. **Assets → Final MP4** (Module 3)

Quality priorities:
- **Audio quality** is critical (professional TTS).
- Visuals must be **contextual**, not generic.
- Prefer cloud APIs over local models to keep hardware requirements low.

## Current module (Module 1) — contract you must preserve

The current pipeline:
- Input: `data/Quran_Surah_*.txt` or per-short segments via `short_video.custom_segments`
- Output: `output/segments.json` or per-short `output/shorts/shorts_quran_<slug>/segments.json`
- Validation enforces unique IDs and full verse coverage when verse-aware.

If you change the output schema, keep it **backwards compatible** or update downstream references/tests accordingly.

## Near-term evolution (how to align Module 1 with the full plan)

Module 1 is expected to evolve from "segmentation only" to "scene orchestration":
- Add fields per scene like:
  - `narration_text` (what TTS will speak)
  - `visual_description` or `visual_prompt` (what the visual generator should create)
  - stable `scene_id` and ordering metadata

Keep the output:
- **Deterministic** (same input → same scene IDs and ordering)
- **Composable** (Module 2 can run per-scene without additional interpretation)

## Planned modules (don't implement unless requested)

- **Module 2 (asset generation)**: cloud TTS + image/video generation; no local gen models.
- **Module 3 (rendering)**: MoviePy/FFmpeg composition, timing from audio durations, optional subtitles/music.

## Secrets / credentials

- Never commit credentials.
- Google credentials must come from ADC (`GOOGLE_APPLICATION_CREDENTIALS`) and env vars.
- Telegram integration (Module 2) uses:
  - `TELEGRAM_BOT_TOKEN`
  - `TELEGRAM_CHAT_ID`

## Repo conventions

- Prefer small, testable pure functions.
- Keep IO at the edges (read input once, write outputs once).
- Use dataclasses/typed structures for scene contracts where practical.

References:
- `PROJECT_DETAILS.md` for the full architecture plan.
