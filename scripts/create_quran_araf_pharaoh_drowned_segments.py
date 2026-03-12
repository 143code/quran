"""Create segments.json for Quran 7:136 - Pharaoh Drowned: Allah's Retribution."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments


def main() -> None:
    out_dir = Path("output/shorts/shorts_quran_araf_pharaoh_drowned")
    spec = SingleVerseSpec(
        book="Quran",
        chapter=7,
        verse=136,
        text="So We inflicted punishment upon them, drowning them in the sea for denying Our signs and being heedless of them.",
        title="Pharaoh Drowned: Allah's Retribution",
        segment_id="quran_araf_pharaoh_drowned",
        day_or_theme="divine_wrath",
    )
    write_single_verse_segments(
        out_dir,
        spec,
        source_path_hint=Path("data/Quran_Surah_7.txt"),
    )
    print(f"Wrote segments.json to {out_dir}")


if __name__ == "__main__":
    main()
