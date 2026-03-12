# Quran Long Video Generation System

## Project objective

Build a **fully automated, agent-driven Python pipeline** that converts structured Quran text (surahs + ayahs) into **high-quality audio-visual videos** — both long-form chapter videos and short-form YouTube Shorts.

## Architecture

```
data/Quran_Surah_*.txt
        │
        ▼
  ┌─────────────┐
  │  Module 1    │  Text → segments.json (scene orchestration)
  └──────┬──────┘
         │
    ┌────┴────┐
    ▼         ▼
┌────────┐ ┌───────────────┐
│Module 2│ │ Short video   │  ← main active pipeline
└───┬────┘ └──────┬────────┘
    │             │
    ▼             ▼
┌────────┐  Scripts → Assets → Grok Videos → Final MP4
│Module 3│
└────────┘
```

| Layer | What it does | Key tech |
|---|---|---|
| **Module 1** | Segments Quran surahs into scenes | spaCy, Python |
| **Module 2** | Long-form TTS + visuals from scenes | Google Cloud TTS, Vertex AI Imagen |
| **Short video** | End-to-end YouTube Shorts pipeline | Gemini LLM, Google TTS, Imagen 3, Grok Imagine, MoviePy |
| **Module 3** | Long-form video assembly (planned) | MoviePy / FFmpeg |

## Setup

```bash
python -m pip install -r requirements.txt
python -m spacy download en_core_web_sm
playwright install msedge          # for Grok video automation
```

### Google Cloud auth

- Set `GOOGLE_APPLICATION_CREDENTIALS` to a service account JSON
- Set `GOOGLE_CLOUD_PROJECT` to your project ID
- Optionally set `VERTEX_LOCATION` (default `us-central1`)

---

## Module 1 — Text segmentation

```bash
python -m long_video.module1.run_module1
```

Reads `data/Quran_Surah_*.txt` → writes `output/segments.json`.

## Module 2 — Long-form assets

```bash
python -m long_video.module2.run_module2              # generate TTS audio + Imagen visuals
python -m long_video.module2.run_module2 --dry-run    # no API calls
```

Outputs: `output/module2/audio/*.wav`, `output/module2/visuals/*.png`, `output/module2/assets_manifest.json`.

### Telegram voice feedback

Module 2 can send a TTS sample to Telegram and wait for your reply.

1. Create a bot via `@BotFather`, set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`
2. Get your chat ID: `python -m long_video.module2.telegram_setup`
3. Run with Telegram: `python -m long_video.module2.run_module2 --limit-scenes intro --skip-visuals --telegram`

---

## Short video — YouTube Shorts pipeline

The short video module is a 5-stage pipeline that turns segments into polished 9:16 vertical shorts.

### Stages

| # | Stage | CLI flag | What it does |
|---|---|---|---|
| 1 | **Script generation** | *(default)* | Gemini LLM writes narration, hooks, CTAs, and cinematic visual prompts per clip |
| 2 | **Asset generation** | `--generate-assets` | Google Cloud TTS audio + Vertex AI Imagen images (one per visual prompt) |
| 3 | **Grok video clips** | `--grok-videos` | Browser automation animates each image into a 6s video via [grok.com/imagine](https://grok.com/imagine) |
| 4 | **Render** | `--render` | MoviePy composites Grok clips + audio + captions into a final MP4 |
| 5 | **AI review** | `--review` | Gemini reviews the rendered video and suggests improvements |

**Audio duration:** Target is **45–60 seconds**. If TTS exceeds 60s, the pipeline regenerates the full script (45–60s word budget) and re-runs TTS, then trims visual prompts so **8–10 Grok clips** are used based on actual audio length. Environment: `SHORTS_DURATION_S` (target, default 45), `SHORTS_DURATION_MAX_S` (max before regen, default 60).

When `--telegram-approval` is used, approval steps run after scripts (visual plan + 3 options + custom) and after first-image generation (2–3 image options to choose from, with a Back option). The pipeline pauses until you reply in Telegram.

When **Telegram is configured** (`TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`), the pipeline sends step updates by default and, after render, sends the **final voice script**, the **final video**, and the **full review** (scores, issues, suggestions) to Telegram.

When `--with-outro` is used, the renderer appends your branded outro clip (`short_video/assets/shorts_end.mp4` by default) as a signature at the end of each short.

### Running the pipeline

**Full pipeline (recommended)** — scripts → assets → Grok clips → render; review runs by default at the end:

```bash
python -m short_video.run_shorts --full-pipeline
```

**Clean run** — wipe shorts data (manifest, assets, grok_videos, videos, reviews; keeps `music/`), then full pipeline:

```bash
python -m short_video.run_shorts --reset-shorts --full-pipeline
```

**Review only** (on already-rendered videos):

```bash
python -m short_video.run_shorts --review
```

**Stage-by-stage:**

```bash
# 1. Generate scripts for one short (verse-of-the-day format)
python -m short_video.run_shorts --formats verse_of_day --limit 1

# 2. Generate TTS audio + starting images
python -m short_video.run_shorts --generate-assets

# 3. Animate images via Grok (one short at a time, resumes automatically)
python -m short_video.run_shorts --grok-videos

# 4. Render final MP4
python -m short_video.run_shorts --render
```

### Grok video generation details

The `--grok-videos` stage uses Playwright to automate Grok Imagine in a persistent Edge browser session:

1. Uploads the starting image (Attach → Animate Image)
2. Waits for the auto-generated video (discards it)
3. Pastes the cinematic description via clipboard
4. Clicks "Make video" to regenerate with the description
5. Downloads the result

**One short at a time** — each run processes only the next incomplete short, then stops. Run the command again to continue to the next one. Already-downloaded clips within a short are skipped automatically.

Video settings (6s, 480p, 9:16) are cached in the browser session. First run requires manual login to Grok — the session persists after that.

### Telegram approval (optional)

With `--telegram-approval`, the pipeline sends a **visual plan** (high-level scenes, first image idea, full audio script) and **3 options + Custom** to Telegram, then waits for your reply (1, 2, 3, CUSTOM, or BACK). If you choose CUSTOM, send your idea in the next message; Gemini regenerates the plan and re-sends it — reply OK to continue or BACK to choose again. After generating 2–3 first-image options, the pipeline sends those to Telegram and waits for you to pick 1, 2, or 3 (or BACK to return to visual plan selection). The final video is always sent to Telegram with the **review score** when available (e.g. after `--review`).

**Requirements:** Same as Module 2 — set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (e.g. via `python -m long_video.module2.telegram_setup` to get your chat ID).

**Timeout:** Use `--telegram-wait N` to set the poll timeout in seconds (default: 600).

### Short formats

| Format | Description |
|---|---|
| `verse_of_day` | Single verse with reflection |
| `did_you_know` | Surprising facts from scripture |
| `character_profile` | Quick character spotlights |
| `modern_application` | Modern-day relevance |

### Custom shorts from specific passages

For highly focused, emotional shorts (for example Surah Ad-Dukhan 44:16, "The Day of the Fiercest Blow"), you can
create a **per-short segments.json** that lives alongside that short's assets:

```text
output/shorts/shorts_quran_dukhan_day_of_revenge/
├── segments.json              # input for this short only
├── shorts_manifest.json
├── assets/
├── grok_videos/
├── reviews/
└── videos/
```

You can build this file manually (matching the Module 1 `output/segments.json` schema),
or programmatically via `short_video/custom_segments.py`:

```python
from pathlib import Path
from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments

out_dir = Path("output/shorts/shorts_quran_dukhan_day_of_revenge")
spec = SingleVerseSpec(
    book="Quran",
    chapter=44,
    verse=16,
    text="On the Day We will deal you the fiercest blow, We will surely inflict punishment.",
    title="The Day of the Fiercest Blow",
    segment_id="quran_dukhan_day_of_revenge",
)
segments_path = write_single_verse_segments(out_dir, spec)
```

Then run the Shorts pipeline pointing at that local `segments.json` and using `--use-local-segments`
so that future runs default to it:

```bash
python -m short_video.run_shorts \
  --input output/shorts/shorts_quran_dukhan_day_of_revenge/segments.json \
  --outdir output/shorts_quran_dukhan_day_of_revenge \
  --formats verse_of_day \
  --duration 60 \
  --full-pipeline \
  --use-local-segments
```

### All CLI options

```bash
python -m short_video.run_shorts --help
```

Key flags:

| Flag | Description |
|---|---|
| `--formats` | Comma-separated format types (default: all four) |
| `--limit N` | Max shorts to generate (0 = all) |
| `--duration N` | Target duration in seconds (default: 45). Acceptable range 45–60s; over 60s triggers script+TTS regen. |
| `--force` | Regenerate cached assets / videos |
| `--dry-run` | Template-only, no API calls |
| `--grok-limit N` | Max clips per short (0 = all) |
| `--no-ken-burns` | Disable Ken Burns effect on static image fallback |
| `--bg-music PATH` | Background music file |
| `--review` | Run AI review on rendered videos (enabled by default in full pipeline) |
| `--auto-improve` | AI review + fix + re-render loop |
| `--continuous-visuals` | One image only; chain clips from last frame of previous (Grok animate) |
| `--telegram-approval` | Send visual plan + first-image options to Telegram and wait for reply (hard gate) |
| `--telegram-wait N` | Telegram poll timeout in seconds (default: 600) |
| `--with-outro` | Append branded outro clip at the end of each short (uses `short_video/assets/shorts_end.mp4` by default) |
| `--outro-path PATH` | Custom outro clip path (overrides default) |
| `--use-local-segments` | Prefer output/shorts/<folder>/segments.json when it exists, keeping custom shorts self-contained |

### Output structure

```
output/shorts/
├── shorts_manifest.json          # master manifest (all scripts + prompts)
├── telegram_approval_state.json  # (when using --telegram-approval) last Telegram update id
├── assets/
│   └── votd_quran_44_16/
│       ├── audio.wav             # TTS narration
│       ├── img_0.png …           # Imagen starting image(s); or img_0_option1..3 when using telegram approval
│       └── assets_meta.json
├── grok_videos/
│   └── votd_quran_44_16/
│       ├── video_0.mp4 … video_7.mp4  # 6s animated clips
│       └── grok_meta.json
├── reviews/
│   └── votd_quran_44_16/
│       └── review_final.json     # (when using --review) scores and suggestions
└── videos/
    └── votd_quran_44_16.mp4      # final rendered short (including branded outro when enabled)

The branded outro file is expected by default at `short_video/assets/shorts_end.mp4`, but you can override it per run using `--outro-path`.
```

---

## Tests

```bash
python -m unittest -v
```

## References

- `PROJECT_DETAILS.md` — full architecture plan
- `AGENTS.md` — agent guidance and module contracts
