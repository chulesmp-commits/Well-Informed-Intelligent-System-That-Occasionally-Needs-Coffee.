from pathlib import Path
import sys
from pydantic_settings import BaseSettings, SettingsConfigDict
from backend.core.version import APP_VERSION

if getattr(sys, "frozen", False):
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    APP_DIR = Path(sys.executable).resolve().parent
else:
    BUNDLE_DIR = Path(__file__).resolve().parent.parent.parent
    APP_DIR = BUNDLE_DIR

BASE_DIR = BUNDLE_DIR


class Settings(BaseSettings):
    winston_name: str = "Winston"
    app_version: str = APP_VERSION
    github_repo: str = "chulesmp-commits/Well-Informed-Intelligent-System-That-Occasionally-Needs-Coffee."
    ollama_base_url: str = "http://127.0.0.1:11434"
    default_ai_model: str = "qwen3.5:9b"
    voice_enabled: bool = True
    tts_voice: str = "en-US-BrianMultilingualNeural"
    data_dir: Path = APP_DIR / "data"

    model_config = SettingsConfigDict(
        env_file=str(APP_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def model_post_init(self, __context: object) -> None:
        if not self.data_dir.is_absolute():
            self.data_dir = (APP_DIR / self.data_dir).resolve()


settings = Settings()