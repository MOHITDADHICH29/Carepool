from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    mock_llm: bool = True
    ai_provider: str = "openai"
    ai_model: str = "gpt-4o-mini"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    database_url: str = "sqlite:///./clinic_followup.db"
    scheduler_interval_seconds: int = 30

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
