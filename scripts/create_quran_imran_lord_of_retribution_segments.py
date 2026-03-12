"""Create segments.json for Quran 3:4 - Allah: Mighty, Lord of Retribution."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments


def main() -> None:
    out_dir = Path("output/shorts/shorts_quran_imran_lord_of_retribution")
    spec = SingleVerseSpec(
        book="Quran",
        chapter=3,
        verse=4,
        text="Allah is All-Mighty; He is the Lord of Retribution.",
        title="Allah: Mighty, Lord of Retribution",
        segment_id="quran_imran_lord_of_retribution",
        day_or_theme="divine_wrath",
    )
    write_single_verse_segments(
        out_dir,
        spec,
        source_path_hint=Path("data/Quran_Surah_3.txt"),
    )
    print(f"Wrote segments.json to {out_dir}")


if __name__ == "__main__":
    main()
