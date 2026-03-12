"""Create segments.json for Quran 8:13 - Whoever Opposes Allah and His Messenger."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments


def main() -> None:
    out_dir = Path("output/shorts/shorts_quran_anfal_oppose_messenger")
    spec = SingleVerseSpec(
        book="Quran",
        chapter=8,
        verse=13,
        text="That is because they opposed Allah and His Messenger. And whoever opposes Allah and His Messenger — indeed, Allah is severe in penalty.",
        title="Whoever Opposes Allah and His Messenger",
        segment_id="quran_anfal_oppose_messenger",
        day_or_theme="muslim_victory",
    )
    write_single_verse_segments(
        out_dir,
        spec,
        source_path_hint=Path("data/Quran_Surah_8.txt"),
    )
    print(f"Wrote segments.json to {out_dir}")


if __name__ == "__main__":
    main()
