from typing import Tuple

import requests

from config import settings
from services.sarvam_stt import SarvamAPIError, SarvamConfigError


def _map_tts_language(language: str) -> str:
    lang = (language or "hi-IN").strip().lower()
    if lang in ("en", "en-in", "english"):
        return "en-IN"
    return "hi-IN"


def synthesize_speech(text: str, language: str = "hi-IN") -> Tuple[str, str]:
    """
    Convert response text to speech using Sarvam AI Text-to-Speech (bulbul:v3).
    Returns (audio_base64, audio_format).
    """
    if not settings.has_sarvam_key:
        raise SarvamConfigError(
            "SARVAM_API_KEY is not configured in the backend .env file. "
            "Voice synthesis requires a valid Sarvam API key."
        )

    clean_text = (text or "").strip()
    if not clean_text:
        raise SarvamAPIError("Cannot synthesize empty text.")
    if len(clean_text) > 2400:
        clean_text = clean_text[:2400]

    headers = {
        "api-subscription-key": settings.SARVAM_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "text": clean_text,
        "language_code": _map_tts_language(language),
        "model": settings.SARVAM_TTS_MODEL,
        "speaker": settings.SARVAM_TTS_SPEAKER,
        "pace": 1.0,
        "speech_sample_rate": 22050,
    }

    try:
        resp = requests.post(
            settings.SARVAM_TTS_URL,
            headers=headers,
            json=payload,
            timeout=12,
        )
    except requests.RequestException as exc:
        raise SarvamAPIError(f"Failed to reach Sarvam TTS API: {exc}") from exc

    if resp.status_code >= 400:
        raise SarvamAPIError(f"Sarvam TTS error ({resp.status_code}): {resp.text}")

    data = resp.json()
    audios = data.get("audios") or []
    if not audios:
        raise SarvamAPIError("Sarvam TTS returned no audio data.")

    return audios[0], "wav"
