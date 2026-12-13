"""Settings from environment variables / `.env`. No secrets live in code."""

import os
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    project_title: str = "AirFone API"
    project_version: str = "2.1.0"

    # SQLite by default (zero setup); MySQL in Docker: mysql+pymysql://user:pass@db:3306/airfone
    database_url: str = "sqlite:///./airfone.db"

    secret_key: str = Field(default="dev-only-insecure-secret-change-me", min_length=16)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120
    password_reset_expire_minutes: int = 30

    # Origins allowed to call the API from a browser (the Angular dev server by default).
    cors_origins: list[str] = ["http://localhost:4200"]
    # Public URL of the web app, used in password-reset links.
    web_base_url: str = "http://localhost:4200"

    # Optional real e-mail delivery. When smtp_host is empty, messages are only stored in
    # the notifications outbox (and logged), which is what development and tests use.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = "AirFone <no-reply@airfone.example>"

    seed_demo_data: bool = False
    # The first admin, created by the seed when no admin exists yet.
    admin_username: str = "admin"
    admin_password: str = "admin12345"

    # Public demo (e.g. the hosted copy): shows one-tap demo logins and a "data resets" banner,
    # protects the seeded demo accounts from lock-out, and lets visitors simulate usage.
    demo_mode: bool = False

    # Folder with the built Angular app. When set, the API also serves the web app from the
    # same origin (one container, used for hosting). Empty in development.
    static_dir: str = ""

    # Background job for auto-renewals and expiry reminders. 0 turns it off (tests do that).
    jobs_interval_minutes: int = 60
    # Days before expiry on which reminders go out.
    reminder_days: list[int] = [3, 1, 0]

    @model_validator(mode="after")
    def _hosted_url(self) -> "Settings":
        # Render sets RENDER_EXTERNAL_URL; use it for links unless WEB_BASE_URL is given.
        hosted = os.environ.get("RENDER_EXTERNAL_URL")
        if hosted and "WEB_BASE_URL" not in os.environ:
            self.web_base_url = hosted.rstrip("/")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
