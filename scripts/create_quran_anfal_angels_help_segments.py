"""Create segments.json for Quran 8:9-10 - When 313 Faced 1000: Allah Sent Angels."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from short_video.custom_segments import QuranMultiVerseSpec, write_multi_verse_segments


def main() -> None:
    out_dir = Path("output/shorts/shorts_quran_anfal_angels_help")
    spec = QuranMultiVerseSpec(
        book="Quran",
        chapter=8,
        verses=[
            (9, "When you appealed to your Lord for help, He responded: I will reinforce you with a thousand angels in succession."),
            (10, "He only made it good news to put your hearts at rest. Victory comes only from Allah."),
        ],
        title="When 313 Faced 1000: Allah Sent Angels",
        segment_id="quran_anfal_angels_help",
        day_or_theme="muslim_victory",
    )
    write_multi_verse_segments(
        out_dir,
        spec,
        source_path_hint=Path("data/Quran_Surah_8.txt"),
    )
    print(f"Wrote segments.json to {out_dir}")


if __name__ == "__main__":
    main()
