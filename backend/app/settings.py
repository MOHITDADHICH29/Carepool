import os

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


VERCEL_DEMO_DATABASE_URL = "sqlite:////tmp/carepool-demo.db"


def default_database_url() -> str:
    if os.getenv("VERCEL") == "1":
        return VERCEL_DEMO_DATABASE_URL
    return "sqlite:///./clinic_followup.db"


def is_vercel_runtime() -> bool:
    return os.getenv("VERCEL") == "1"


class Settings(BaseSettings):
    mock_llm: bool = True
    ai_provider: str = "openai"
    ai_model: str = "gpt-4o-mini"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    database_url: str = Field(default_factory=default_database_url)
    scheduler_interval_seconds: int = 30

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
