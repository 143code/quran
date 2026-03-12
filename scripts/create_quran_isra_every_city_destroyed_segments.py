"""Create segments.json for Quran 17:58 - No City Escapes."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments


def main() -> None:
    out_dir = Path("output/shorts/shorts_quran_isra_every_city_destroyed")
    spec = SingleVerseSpec(
        book="Quran",
        chapter=17,
        verse=58,
        text="There is no city but that We will destroy it before the Day of Resurrection or punish it with a severe punishment.",
        title="No City Escapes",
        segment_id="quran_isra_every_city_destroyed",
        day_or_theme="divine_wrath",
    )
    write_single_verse_segments(
        out_dir,
        spec,
        source_path_hint=Path("data/Quran_Surah_17.txt"),
    )
    print(f"Wrote segments.json to {out_dir}")


if __name__ == "__main__":
    main()
