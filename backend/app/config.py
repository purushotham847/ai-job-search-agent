from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "local"
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    data_dir: str = ""
    api_auth_token: str = ""
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2:3b"
    ollama_timeout_seconds: int = 90

    discovery_timeout_seconds: int = 20
    max_jobs_per_source: int = 40
    playwright_headless: bool = False

    @property
    def resolved_data_dir(self) -> Path:
        path = Path(self.data_dir) if self.data_dir else DEFAULT_DATA_DIR
        return path.resolve()

    @property
    def db_path(self) -> Path:
        return self.resolved_data_dir / "applications.db"

    @property
    def documents_dir(self) -> Path:
        return self.resolved_data_dir / "documents"

    @property
    def backups_dir(self) -> Path:
        return self.resolved_data_dir / "backups"

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def ensure_dirs(self) -> None:
        self.resolved_data_dir.mkdir(parents=True, exist_ok=True)
        for sub in ("master", "resumes", "cover_letters", "evidence"):
            (self.documents_dir / sub).mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
