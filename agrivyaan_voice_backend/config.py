import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Settings:
    APP_TITLE: str = "AgriVyaan Farmer Voice Assistant"
    APP_VERSION: str = "1.0.0"
    DB_PATH: str = os.getenv("AGRIVYAAN_DB_PATH", str(BASE_DIR / "agrivyaan.db"))

    # Sarvam AI configuration
    SARVAM_API_KEY: str = os.getenv("SARVAM_API_KEY", "").strip()
    SARVAM_STT_URL: str = "https://api.sarvam.ai/speech-to-text"
    SARVAM_TTS_URL: str = "https://api.sarvam.ai/text-to-speech"
    SARVAM_CHAT_URL: str = "https://api.sarvam.ai/v1/chat/completions"

    SARVAM_STT_MODEL: str = os.getenv("SARVAM_STT_MODEL", "saaras:v4")
    SARVAM_TTS_MODEL: str = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
    SARVAM_TTS_SPEAKER: str = os.getenv("SARVAM_TTS_SPEAKER", "shubh")
    SARVAM_LLM_MODEL: str = os.getenv("SARVAM_LLM_MODEL", "sarvam-105b")

    @property
    def has_sarvam_key(self) -> bool:
        key = self.SARVAM_API_KEY
        return bool(key) and key != "your_api_key_here"


settings = Settings()
