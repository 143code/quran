from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class IntakeResult:
    path: Path
    text: str


def read_text_file(path: Path) -> IntakeResult:
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    if not path.is_file():
        raise OSError(f"Input path is not a file: {path}")

    # Try common encodings; utf-8-sig handles BOM cleanly.
    last_err: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return IntakeResult(path=path, text=path.read_text(encoding=encoding))
        except Exception as e:  # noqa: BLE001
            last_err = e

    raise OSError(f"Failed reading input file: {path}. Last error: {last_err}")

