import mimetypes
from pathlib import Path
from typing import Optional

import requests

from config import settings


class SarvamConfigError(RuntimeError):
    """Raised when Sarvam API credentials are missing."""


class SarvamAPIError(RuntimeError):
    """Raised when Sarvam API returns an error or network failure."""


def _map_stt_params(language: str) -> dict:
    lang = (language or "hi-IN").strip().lower()
    if lang in ("en", "en-in", "english"):
        # Omit language_code so Saaras v4 auto-detects any spoken language while keeping clean text
        return {"mode": "transcribe"}
    # Codemix without forced language_code allows Hindi, Hinglish, English, and regional languages
    return {"mode": "codemix"}


def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "recording.wav",
    language: str = "hi-IN",
    content_type: Optional[str] = None,
) -> str:
    """Transcribe speech using Sarvam AI REST Speech-to-Text (saaras:v4)."""
    if not settings.has_sarvam_key:
        raise SarvamConfigError(
            "SARVAM_API_KEY is not configured in the backend .env file. "
            "Voice transcription requires a valid Sarvam API key."
        )

    if not audio_bytes:
        raise SarvamAPIError("Empty audio file received.")

    guessed_type = content_type or mimetypes.guess_type(filename)[0]
    if not guessed_type:
        ext = Path(filename).suffix.lower()
        guessed_type = {
            ".wav": "audio/wav",
            ".m4a": "audio/mp4",
            ".mp4": "audio/mp4",
            ".mp3": "audio/mpeg",
            ".aac": "audio/aac",
            ".ogg": "audio/ogg",
            ".opus": "audio/opus",
            ".webm": "audio/webm",
        }.get(ext, "audio/wav")

    stt_params = _map_stt_params(language)
    headers = {
        "api-subscription-key": settings.SARVAM_API_KEY,
    }
    data = {
        "model": settings.SARVAM_STT_MODEL,
        "mode": stt_params["mode"],
    }
    if "language_code" in stt_params:
        data["language_code"] = stt_params["language_code"]
    files = {
        "file": (filename, audio_bytes, guessed_type),
    }

    try:
        resp = requests.post(
            settings.SARVAM_STT_URL,
            headers=headers,
            data=data,
            files=files,
            timeout=12,
        )
    except requests.RequestException as exc:
        raise SarvamAPIError(f"Failed to reach Sarvam STT API: {exc}") from exc

    if resp.status_code >= 400:
        raise SarvamAPIError(f"Sarvam STT error ({resp.status_code}): {resp.text}")

    payload = resp.json()
    transcript = (payload.get("transcript") or "").strip()
    if not transcript:
        raise SarvamAPIError("Sarvam STT returned an empty transcript. Please speak clearly and try again.")
    return transcript
