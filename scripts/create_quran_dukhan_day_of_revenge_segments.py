"""Create segments.json for Quran 44:16 - The Day of the Fiercest Blow."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments


def main() -> None:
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


if __name__ == "__main__":
    main()
