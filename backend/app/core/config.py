from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VCLEAN_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://vclean:vclean@localhost:5432/vclean"
    env: str = "dev"


settings = Settings()
