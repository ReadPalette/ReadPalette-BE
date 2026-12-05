from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


BASE_DIR = Path(__file__).resolve().parents[2]
YES24_BASIC_DAILY_LIMIT = 20_000
YES24_BASIC_SECOND_LIMIT = 10


class Settings(BaseSettings):
    APP_ENV: Literal["development", "production"] = "development"
    PRODUCTION_ALLOWED_HOST: str = ""
    LIMITER_LOCK_PATH: str = "/var/lib/readpalette/limiter.lock"

    MYSQL_DATABASE: str
    MYSQL_USER: str
    MYSQL_PASSWORD: SecretStr

    MYSQL_PORT: int = 3306
    DB_HOST: str = "db"
    DB_PORT: int = 3306
    APP_PORT: int = 8000

    YES24_API_KEY: SecretStr = SecretStr("")
    YES24_BASE_URL: str = "https://apis.yes24.com/v1"
    YES24_LIVE_ENABLED: bool = False
    YES24_DAILY_BUDGET: int = Field(default=0, ge=0)
    YES24_SECOND_BUDGET: int = Field(default=0, ge=0)
    YES24_MINUTE_BUDGET: int = Field(default=0, ge=0)
    YES24_CONCURRENCY: int = Field(default=0, ge=0)
    YES24_METADATA_CACHE_TTL_SECONDS: int = Field(default=0, ge=0)
    YES24_METADATA_CACHE_MAX_ENTRIES: int = Field(default=1024, ge=1)

    JWT_SECRET_KEY: SecretStr = SecretStr("")
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default=60,
        ge=1,
        le=1440,
    )

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    @model_validator(mode="after")
    def validate_production(self):
        if self.APP_ENV != "production":
            return self
        if len(self.JWT_SECRET_KEY.get_secret_value().strip().encode()) < 32:
            raise ValueError("Production JWT_SECRET_KEY requires at least 32 bytes.")
        if not self.MYSQL_PASSWORD.get_secret_value().strip() or self.MYSQL_USER.casefold() == "root":
            raise ValueError("Production requires a dedicated database user and password.")
        host = self.PRODUCTION_ALLOWED_HOST
        if not host or any(not (character.isascii() and (character.isalnum() or character in ".-")) for character in host):
            raise ValueError("PRODUCTION_ALLOWED_HOST must be a hostname or IPv4 address.")
        if (
            self.YES24_DAILY_BUDGET > YES24_BASIC_DAILY_LIMIT
            or self.YES24_SECOND_BUDGET > YES24_BASIC_SECOND_LIMIT
            or self.YES24_MINUTE_BUDGET > 60 * YES24_BASIC_SECOND_LIMIT
        ):
            raise ValueError("Configured YES24 budgets exceed the basic key limits.")
        if self.YES24_LIVE_ENABLED:
            if not self.YES24_API_KEY.get_secret_value().strip():
                raise ValueError("YES24_API_KEY is required when live lookup is enabled.")
            if (
                self.YES24_CONCURRENCY <= 0
                or not 0 < self.YES24_SECOND_BUDGET <= self.YES24_MINUTE_BUDGET <= self.YES24_DAILY_BUDGET
            ):
                raise ValueError("Configure positive YES24 concurrency and ordered second, minute and daily limits.")
        return self

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="mysql+aiomysql",
            username=self.MYSQL_USER,
            password=self.MYSQL_PASSWORD.get_secret_value(),
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=self.MYSQL_DATABASE,
            query={"charset": "utf8mb4"},
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
