from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Module1Config:
    project_root: Path
    input_path: Path
    output_path: Path
    spacy_model: str = "en_core_web_sm"
    segmentation_strategy: str = "auto"  # "auto" | "verse" | "sentence"


def default_config(project_root: Path | None = None) -> Module1Config:
    root = project_root or Path(__file__).resolve().parents[2]
    input_path = root / "data" / "Genesis_Chapter_1.txt"
    output_path = root / "output" / "segments.json"
    return Module1Config(project_root=root, input_path=input_path, output_path=output_path)

