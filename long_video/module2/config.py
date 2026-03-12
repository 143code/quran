from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv() -> None:
    """Load .env from the project root if present (requires python-dotenv)."""
    try:
        from dotenv import load_dotenv  # type: ignore

        root = Path(__file__).resolve().parents[2]
        env_file = root / ".env"
        if env_file.exists():
            load_dotenv(env_file, override=False)
    except ImportError:
        pass


_load_dotenv()


@dataclass(frozen=True)
class Module2Config:
    project_root: Path
    input_path: Path
    out_dir: Path

    # Google Cloud / Vertex AI
    gcp_project: str | None
    vertex_location: str

    # Audio (Google Cloud Text-to-Speech)
    language_code: str = "en-US"
    voice_name: str | None = None
    tts_sample_rate_hz: int = 24000

    # Visuals (Vertex AI Imagen)
    imagen_model: str = "imagen-3.0-generate-002"
    image_aspect_ratio: str = "16:9"
    safety_filter_level: str = "block_some"
    person_generation: str = "allow_adult"


def default_config(project_root: Path | None = None) -> Module2Config:
    root = project_root or Path(__file__).resolve().parents[2]
    return Module2Config(
        project_root=root,
        input_path=root / "output" / "segments.json",
        out_dir=root / "output" / "module2",
        gcp_project=os.getenv("GOOGLE_CLOUD_PROJECT"),
        vertex_location=os.getenv("VERTEX_LOCATION", "us-central1"),
        language_code=os.getenv("TTS_LANGUAGE_CODE", "en-US"),
        voice_name=os.getenv("TTS_VOICE_NAME"),
    )

