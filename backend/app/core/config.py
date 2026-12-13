from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import PostgresDsn, SecretStr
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
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
