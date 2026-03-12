# Creating Shorts

Shorts are **verse-of-the-day style videos** generated from scripture by the project’s shorts pipeline. Each short combines a script (hook, verse, closing), TTS audio, images (and optionally Grok video clips), and is rendered to a single MP4 with optional review and Telegram delivery.

---

## Prerequisites

- **Run from project root** (e.g. `c:\Users\yadhu\OneDrive\Documents\Code\bible`). Use the same shell for all commands below.
- **Python environment** with project dependencies installed.
- **KJV source:** To extract new chapters (e.g. Genesis 2, 3), you need the full KJV text at `data/gutenberg_kjv.txt` (e.g. from [Project Gutenberg](https://www.gutenberg.org/)). Genesis 1 and 2 chapter files may already exist under `data/`.
- **Optional — Telegram:** Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to receive the review, video, and approval poll after a short is rendered.

---

## Output layout: one folder per chapter

All shorts output for a given chapter lives in **one folder**. There is no mixing between chapters.

| Chapter   | Output folder              |
|----------|----------------------------|
| Genesis 1 | `output/shorts/` (default) |
| Genesis 2 | `output/shorts_genesis2/`  |
| Genesis 3 | `output/shorts_genesis3/`  |
| …        | `output/shorts_genesisN/`  |

Each folder contains:

- `manifest.json` — script and metadata per short
- `assets/` — TTS audio and images per short
- `grok_videos/` — Grok-generated clips (if used)
- `videos/` — rendered MP4s (and SRT)
- `reviews/` — AI review results per short

When you run shorts via this assistant, each individual short run is placed in its own
subfolder under `output/shorts/`, using the pattern:

- `output/shorts/minute_HH_dd_mm_Short_Details/`
  - `minute` — literal prefix for shorts
  - `HH` — hour (24h) when the short was created
  - `dd` — day of the month
  - `mm` — month
  - `Short_Details` — slugified description of the short (e.g. `Genesis1_CreationOfLight`)

All assets, manifest, Grok videos, and rendered MP4s for that short live inside this
per-short folder.

---

## Steps to create shorts (for any chapter)

### 1. Extract the chapter from KJV (if needed)

If you don’t already have `data/Genesis_Chapter_N.txt` for the chapter you want:

```bash
python scripts/extract_genesis1.py --chapter N
```

This creates `data/Genesis_Chapter_N.txt`. The extract script supports chapter numbers that are defined in it (e.g. 1, 2, and 3 once chapter 3 is added).

### 2. Run Module 1 to get segments

Module 1 turns the chapter text into a structured segments file (one segment per verse for non–Genesis-1 chapters):

```bash
python -m long_video.module1.run_module1 --input data/Genesis_Chapter_N.txt --output output/segments_genesisN.json
```

### 3. Run the shorts pipeline with a separate output directory

Use `--input` and `--outdir` so all output for this chapter goes into its own folder:

```bash
python -m short_video.run_shorts --input output/segments_genesisN.json --outdir output/shorts_genesisN --from-scratch --limit 1
```

- `--from-scratch` regenerates script, assets, Grok videos, and render. Omit it to reuse existing assets in that output folder.
- `--limit 1` processes one short; increase or omit to process more.

**Example — Genesis 2:**

```bash
python scripts/extract_genesis1.py --chapter 2
python -m long_video.module1.run_module1 --input data/Genesis_Chapter_2.txt --output output/segments_genesis2.json
python -m short_video.run_shorts --input output/segments_genesis2.json --outdir output/shorts_genesis2 --from-scratch --limit 1
```

All Genesis 2 shorts and assets will be under `output/shorts_genesis2/`.

If you want to use the per-short folder naming convention directly from the CLI, provide
an additional description via `--short-details` and keep the base output directory
pointing at `output/shorts`:

```bash
python -m short_video.run_shorts \
  --input output/segments_genesis2.json \
  --outdir output/shorts \
  --short-details "Genesis 2 Verse 1" \
  --from-scratch \
  --limit 1
```

This will create a folder such as `output/shorts/minute_14_10_03_Genesis_2_Verse_1/`
and place all assets and outputs for that short inside it.

---

## First time (Genesis 1)

For Genesis 1, the pipeline defaults use `data/Genesis_Chapter_1.txt` and `output/segments.json` / `output/shorts/`. You can run the shorts pipeline **without** `--input` or `--outdir`:

```bash
python -m short_video.run_shorts --from-scratch --limit 1
```

For the full set of flags and options, see the command reference below.

---

## Quick reference

- **Full command reference:** [SHORTS_COMMANDS.md](../SHORTS_COMMANDS.md) — all flags (`--duration`, `--limit`, `--reset-shorts`, `--grok-videos`, `--render`, Telegram, watermark check, etc.).
- **From scratch vs reuse:** Use `--from-scratch` to regenerate everything for that output folder; without it, existing assets in that folder are reused.
