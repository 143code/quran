"""Create segments.json for Quran 14:47 - Allah Never Breaks His Promise."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from short_video.custom_segments import SingleVerseSpec, write_single_verse_segments


def main() -> None:
    out_dir = Path("output/shorts/shorts_quran_ibrahim_promise_retribution")
    spec = SingleVerseSpec(
        book="Quran",
        chapter=14,
        verse=47,
        text="Allah will not break His promise to His messengers. Allah is indeed All-Mighty, Lord of Retribution.",
        title="Allah Never Breaks His Promise",
        segment_id="quran_ibrahim_promise_retribution",
        day_or_theme="divine_wrath",
    )
    write_single_verse_segments(
        out_dir,
        spec,
        source_path_hint=Path("data/Quran_Surah_14.txt"),
    )
    print(f"Wrote segments.json to {out_dir}")


if __name__ == "__main__":
    main()
