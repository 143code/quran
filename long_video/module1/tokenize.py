from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TokenizeResult:
    model: str
    sentences: list[str]


def spacy_sentence_tokenize(text: str, *, model: str) -> TokenizeResult:
    if not text.strip():
        return TokenizeResult(model=model, sentences=[])

    try:
        import spacy  # type: ignore
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(
            "spaCy is not installed. Run: pip install -r requirements.txt"
        ) from e

    try:
        nlp = spacy.load(model)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(
            f"spaCy model '{model}' not found. Run: python -m spacy download {model}"
        ) from e

    doc = nlp(text)
    sents = [s.text.strip() for s in doc.sents if s.text.strip()]
    return TokenizeResult(model=model, sentences=sents)

