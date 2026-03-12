from __future__ import annotations

import io
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TtsResult:
    audio_path: Path
    duration_s: float | None
    language_code: str
    voice_name: str | None
    sample_rate_hz: int | None
    audio_encoding: str


def _wav_duration_seconds(wav_bytes: bytes) -> float:
    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
        frames = w.getnframes()
        rate = w.getframerate()
        return 0.0 if rate == 0 else frames / float(rate)


class GoogleCloudTts:
    """Google Cloud Text-to-Speech.

    Imports are lazy so `--dry-run` works without Google deps installed.
    """

    def synthesize(
        self,
        *,
        text: str,
        out_path: Path,
        language_code: str,
        voice_name: str | None,
        sample_rate_hz: int,
        speaking_rate: float = 1.0,
    ) -> TtsResult:
        from google.cloud import texttospeech  # type: ignore

        client = texttospeech.TextToSpeechClient()

        synthesis_input = texttospeech.SynthesisInput(text=text)
        if voice_name:
            voice = texttospeech.VoiceSelectionParams(name=voice_name, language_code=language_code)
        else:
            voice = texttospeech.VoiceSelectionParams(
                language_code=language_code,
                ssml_gender=texttospeech.SsmlVoiceGender.NEUTRAL,
            )

        suffix = out_path.suffix.lower()
        if suffix == ".mp3":
            encoding = texttospeech.AudioEncoding.MP3
            encoding_label = "mp3"
            audio_config = texttospeech.AudioConfig(
                audio_encoding=encoding,
                speaking_rate=speaking_rate,
            )
        elif suffix in (".wav", ".linear16"):
            encoding = texttospeech.AudioEncoding.LINEAR16
            encoding_label = "linear16"
            audio_config = texttospeech.AudioConfig(
                audio_encoding=encoding,
                sample_rate_hertz=sample_rate_hz,
                speaking_rate=speaking_rate,
            )
        else:
            raise ValueError(f"Unsupported audio file extension for TTS: {out_path.suffix!r}")

        response = client.synthesize_speech(
            request={
                "input": synthesis_input,
                "voice": voice,
                "audio_config": audio_config,
            }
        )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(response.audio_content)

        duration_s = _wav_duration_seconds(response.audio_content) if suffix in (".wav", ".linear16") else None
        return TtsResult(
            audio_path=out_path,
            duration_s=duration_s,
            language_code=language_code,
            voice_name=voice_name,
            sample_rate_hz=sample_rate_hz if suffix in (".wav", ".linear16") else None,
            audio_encoding=encoding_label,
        )

