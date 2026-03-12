from __future__ import annotations

import re


_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def clean_text_preserve_lines(text: str) -> str:
    """
    Cleans text for downstream parsing while preserving line breaks.
    Assumes verse-per-line sources are possible.
    """
    if not text:
        return ""

    # Normalize newlines
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    # Remove control chars (keep \n and \t)
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    # Normalize whitespace within lines
    cleaned = "\n".join(" ".join(line.strip().split()) for line in cleaned.split("\n"))
    # Collapse repeated blank lines
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned

