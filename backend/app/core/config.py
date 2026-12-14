from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Tìm backend/.env dựa trên vị trí file, kể cả khi chạy từ thư mục gốc.
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: PostgresDsn
    local_owner_id: UUID | None = None
    log_level: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"] = "INFO"
    env: Literal["dev", "prod"] = "dev"
    log_json: bool = False
    screening_agent: Literal["fixed", "llm"] = "fixed"
    gap_max_search_rounds: int = Field(default=1, ge=1)
    screening_max_candidates: int = Field(default=100, ge=1, le=10000)
    screening_max_attempts: int = Field(default=2, ge=1, le=5)
    max_abstract_chars: int = Field(default=3000, ge=200, le=20000)
    groq_api_key: SecretStr | None = None
    groq_api_key1: SecretStr | None = None
    groq_api_key2: SecretStr | None = None
    groq_api_key3: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"


    def groq_stage_keys(self) -> dict[str, SecretStr]:
        legacy_key = self.groq_api_key
        stages = {
            "planning": self.groq_api_key1,
            "screening": self.groq_api_key2,
            "reading": self.groq_api_key3,
        }
        keys = {}
        for stage, key in stages.items():
            key = key if key and key.get_secret_value().strip() else legacy_key
            if key and key.get_secret_value().strip():
                keys[stage] = key
        return keys


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
