"""Create segments.json for Quran 3:56 - Punishment in This World and the Next."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments


def main() -> None:
    out_dir = Path("output/shorts/shorts_quran_imran_severe_punishment")
    spec = SingleVerseSpec(
        book="Quran",
        chapter=3,
        verse=56,
        text="Those who disbelieve — I will punish them with a severe punishment in this world and the Hereafter.",
        title="Punishment in This World and the Next",
        segment_id="quran_imran_severe_punishment",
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
