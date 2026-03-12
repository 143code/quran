from __future__ import annotations


def default_narration_text(*, segment_full_text: str, segment_raw: dict) -> str:
    narration = segment_raw.get("narration_text")
    if isinstance(narration, str) and narration.strip():
        return narration.strip()
    return segment_full_text.strip()


def default_visual_prompt(*, title: str, narration_text: str, segment_raw: dict) -> str:
    explicit = segment_raw.get("visual_prompt") or segment_raw.get("visual_description")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()

    # Keep prompts consistent and safe for an images-only MVP.
    base = (
        "High-quality cinematic biblical illustration, dramatic lighting, ultra-detailed, 4k. "
        "No text, no captions, no watermarks, no logos. "
        "Reverent tone. "
        f"Scene title: {title}. "
        f"Scene context: {narration_text}"
    )
    return base

