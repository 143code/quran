## Quran Shorts — Starting Point

This document captures the workflow we set up for **one-off, high‑quality Quran shorts**, using Surah Ad-Dukhan 44:16 ("The Day of the Fiercest Blow") as the example. You can follow the same pattern for any future short.

---

## 1. Concept: per‑short folder with its own `segments.json`

For each short, we keep **everything self‑contained** in its own folder under `output/shorts/`:

- `output/shorts/shorts_<slug>/`
  - `segments.json` — custom Module‑1‑style input for this short only
  - `shorts_manifest.json` — scripts + metadata for this short
  - `assets/` — TTS audio, images, meta
  - `videos/` — rendered MP4(s)
  - `reviews/` — AI review artifacts

Example for Surah Ad-Dukhan 44:16:

- Folder: `output/shorts/shorts_quran_dukhan_day_of_revenge`
- Segment ID: `quran_dukhan_day_of_revenge`
- Title: "The Day of the Fiercest Blow"

The **only required input** is a small `segments.json` that looks like a single‑segment Module 1 output.

---

## 2. Defining the verse with `SingleVerseSpec`

We use `short_video.custom_segments.SingleVerseSpec` to build that `segments.json` in a consistent way.

Example (Surah Ad-Dukhan 44:16):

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
    day_or_theme="divine_wrath",
)

write_single_verse_segments(
    out_dir,
    spec,
    source_path_hint=Path("data/Quran_Surah_44.txt"),
)

print(f"Wrote segments.json to {out_dir}")
```

Recommended location for scripts like this:

- `scripts/create_quran_<slug>_segments.py`

Run once from the repo root:

```powershell
python scripts/create_quran_dukhan_day_of_revenge_segments.py
```

This writes:

- `output/shorts/shorts_quran_dukhan_day_of_revenge/segments.json`

---

## 3. Running the shorts pipeline for a single custom short

Once the per‑short `segments.json` exists, you generate everything (script, assets, video, review) with `short_video.run_shorts`.

### 3.1. PowerShell syntax (Windows)

In **PowerShell**, use a backtick `` ` `` for line continuation, or a single long line.

**From‑scratch full pipeline** for Surah Ad-Dukhan 44:16:

```powershell
python -m short_video.run_shorts `
  --outdir output/shorts_quran_dukhan_day_of_revenge `
  --use-local-segments `
  --from-scratch
```

Key flags:

- `--outdir output/shorts_quran_dukhan_day_of_revenge`  
  - Puts all outputs under `output/shorts/shorts_quran_dukhan_day_of_revenge/`.
- `--use-local-segments`  
  - Makes the pipeline read `output/shorts/shorts_quran_dukhan_day_of_revenge/segments.json`
    instead of the global `output/segments.json`.
- `--from-scratch`  
  - Deletes old manifest, assets, videos, and reviews for that short, then regenerates everything.

By default, a full‑pipeline run will now also:

- Generate **Grok video clips** from the images.
- Use those Grok clips as the main visuals in the final rendered short.

You **do not** need to pass `--grok-videos` for this; it is the default for full‑pipeline runs unless you override it via an environment variable (see below).

**Shorter reruns** (keep existing assets/video if present):

```powershell
python -m short_video.run_shorts `
  --outdir output/shorts_quran_dukhan_day_of_revenge `
  --use-local-segments
```

This will:

- Re‑generate scripts if needed.
- Reuse assets and videos where possible.

### 3.2. What gets produced

After a successful `--from-scratch` run you should have, for example:

- `output/shorts/shorts_quran_dukhan_day_of_revenge/shorts_manifest.json`
- `output/shorts/shorts_quran_dukhan_day_of_revenge/assets/…`
- `output/shorts/shorts_quran_dukhan_day_of_revenge/videos/<short_id>_YYYY-MM-DD_HH-MM-SS.mp4`
- `output/shorts/shorts_quran_dukhan_day_of_revenge/reviews/…`

That final MP4 is ready to upload to YouTube Shorts / TikTok / Reels.

---

## 4. Adapting this pattern to new stories

To create a **new** short (new "best story"):

1. **Pick the verse** (or single key verse) and give it:
   - `segment_id` — stable slug (e.g. `quran_araf_pharaoh_drowned`)
   - `title` — human‑friendly title
2. **Create a segments script**:
   - Copy `scripts/create_quran_dukhan_day_of_revenge_segments.py`
   - Adjust `book`, `chapter`, `verse`, `text`, `title`, `segment_id`, `day_or_theme`, and `out_dir`.
3. **Run the script** to create `segments.json` in the right `output/shorts/shorts_quran_<slug>/` folder.
4. **Run `short_video.run_shorts`** with:
   - `--outdir output/shorts_quran_<slug>`
   - `--use-local-segments`
   - `--from-scratch` when you want a full fresh generation.

From there, you can iterate (re‑run with or without `--from-scratch`) until the short feels perfect.

---

## 5. Grok video defaults and overrides

By design, the **standard full‑pipeline** flow (either `--from-scratch`, `--full-pipeline`, or "no stage flags" which defaults to full pipeline) will:

- Run **Grok video generation** after assets and before render.
- Render the final short using those Grok video clips.

If needed, you can override this behavior without changing code:

- To **disable Grok by default** (only run it when `--grok-videos` is explicitly passed), set:

  ```powershell
  $env:SHORTS_GROK_DEFAULT = "false"
  ```

- To **force Grok‑on default** (the normal behavior), set:

  ```powershell
  $env:SHORTS_GROK_DEFAULT = "true"
  ```

Valid "false" values: `false`, `0`, `no`, `off`, `disable`, `disabled` (case‑insensitive).  
Valid "true" values: `true`, `1`, `yes`, `on`, `enable`, `enabled`.
