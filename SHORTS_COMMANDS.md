# Shorts pipeline commands

Run from project root: `c:\Users\yadhu\OneDrive\Documents\Code\bible`

## From scratch (regenerate everything)

To get a **new script, new TTS, new images, new Grok videos, and new render** (no reuse of cached assets or Grok clips), you must clear existing output first. Without this, the pipeline reuses existing `output/shorts/assets/` and `output/shorts/grok_videos/`.

**Recommended:** use `--from-scratch` (reset + full pipeline in one flag):

```bash
python -m short_video.run_shorts --from-scratch
```

Or explicitly:

```bash
python -m short_video.run_shorts --reset-shorts --full-pipeline
```

Or (same effect; no flags defaults to full pipeline):

```bash
python -m short_video.run_shorts --reset-shorts
```

**What runs:** Script gen → Asset gen (TTS + images) → Grok videos → Render → Review.  
If Telegram is configured, after review it sends full review + video + poll ("Should I recreate another video?").  
Poll wait timeout: **1 hour** (`telegram_wait_seconds`, config default 3600).  
If you vote **Yes**, the pipeline runs again from scratch (reset + full run). If **No** or timeout, it exits.

## Optional flags

| Flag | Description |
|------|-------------|
| `--from-scratch` | Same as `--reset-shorts --full-pipeline` (regenerate script, assets, Grok videos, render) |
| `--reset-shorts` | Delete manifest, assets, grok_videos, videos, reviews before running |
| `--duration 45` | Target length in seconds (default 45) |
| `--limit 1` | Number of shorts to process (default 1) |
| `--with-outro` | Append branded outro clip (e.g. `short_video/assets/shorts_end.mp4`) |
| `--outro-path <path>` | Custom outro clip path |
| `SHORTS_REVIEW_ENABLED=false` | Skip AI review step (env var) |
| `--grok-videos` | Run only Grok video generation |
| `--render` | Run only render (existing assets to MP4) |
| `--send-telegram-only` | Only send latest rendered video to Telegram (no pipeline) |

## Grok watermark removal

Rendered shorts that use Grok clips have the Grok watermark removed via FFmpeg `delogo` (bottom-right region by default). To disable: set `SHORTS_GROK_WATERMARK_REMOVE=false`. To verify that no watermark remains, extract a frame and use the prompt:

```bash
python scripts/check_watermark.py --latest
```

This writes a PNG frame next to the latest video and prints the prompt you can use with that image (e.g. in a vision model or manual check): *"Does this image show a logo, watermark, or branding (e.g. text or logo in a corner)? Answer only: Yes or No."*

## Another chapter (e.g. Genesis 2) — separate output folder

To keep **Genesis 1** and **Genesis 2** (or other chapters) completely separate, use a dedicated segments file and a dedicated shorts output directory. Nothing is mixed with `output/shorts/`.

1. **Extract the chapter** from the KJV source (from project root, with `PYTHONPATH` set if needed):

   ```bash
   python scripts/extract_genesis1.py --chapter 2
   ```
   Creates `data/Genesis_Chapter_2.txt`.

2. **Run Module 1** for that chapter and write to a separate segments file:

   ```bash
   python -m long_video.module1.run_module1 --input data/Genesis_Chapter_2.txt --output output/segments_genesis2.json
   ```

3. **Run the shorts pipeline** with a **separate output directory**:

   ```bash
   python -m short_video.run_shorts --input output/segments_genesis2.json --outdir output/shorts_genesis2 --from-scratch --limit 1
   ```

   All Genesis 2 shorts output (manifest, assets, grok_videos, videos, reviews) goes under `output/shorts_genesis2/`. Genesis 1 remains under `output/shorts/`.

## Environment (for Telegram)

- `TELEGRAM_BOT_TOKEN` – Bot token
- `TELEGRAM_CHAT_ID` – Chat ID for sending review + video + poll
- `SHORTS_TELEGRAM_WAIT_SECONDS` – Poll wait in seconds (default 3600 = 1 hr)
