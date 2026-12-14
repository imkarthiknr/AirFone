"""Settings from environment variables / `.env`. No secrets live in code."""

import os
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "sqlite:///./airfone.db"


def normalize_database_url(url: str) -> str:
    """Accept the URL a provider hands out and pick the driver this app ships with.

    Neon, Render and Heroku give `postgres://` or `postgresql://` URLs, which SQLAlchemy would
    map to psycopg2; AirFone uses psycopg 3. An empty value (an unset host variable) falls back
    to the SQLite default.
    """
    url = url.strip()
    if not url:
        return DEFAULT_DATABASE_URL
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    project_title: str = "AirFone API"
    project_version: str = "2.4.0"

    # SQLite by default (zero setup); MySQL in Docker: mysql+pymysql://user:pass@db:3306/airfone;
    # Postgres for hosting (e.g. Neon): postgresql://user:pass@host/db?sslmode=require.
    database_url: str = DEFAULT_DATABASE_URL

    secret_key: str = Field(default="dev-only-insecure-secret-change-me", min_length=16)
    jwt_algorithm: str = "HS256"
    # Access tokens are short-lived and kept in the browser's memory only. A refresh token in an
    # httpOnly cookie keeps people signed in and is rotated on every use.
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 14
    admin_session_hours: int = 12
    password_reset_expire_minutes: int = 30
    # Send the refresh cookie over HTTPS only. Turn off only for plain-HTTP setups (tests).
    cookie_secure: bool = True

    # Brute-force protection: an account locks for `lockout_minutes` after this many wrong
    # passwords in a row, and one IP address may fail this many sign-ins per window.
    # 0 turns either off. Shared demo accounts never lock in demo mode.
    lockout_threshold: int = 5
    lockout_minutes: int = 15
    login_failures_per_ip: int = 20
    # Sign-ups and password-reset e-mails per IP address per window.
    registrations_per_ip: int = 10
    reset_requests_per_ip: int = 5
    rate_limit_window_minutes: int = 15
    # Audit events and expired sessions are deleted after this many days.
    audit_retention_days: int = 90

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
    # Shared secret for POST /api/v1/jobs/run, which an outside scheduler (the GitHub Actions
    # workflow) calls so jobs still run on hosts that sleep. Empty turns the endpoint off.
    jobs_token: str = ""
    # Failed e-mails are retried with exponential backoff, up to this many attempts in all.
    notification_max_attempts: int = 5
    # Days before expiry on which reminders go out.
    reminder_days: list[int] = [3, 1, 0]

    # Observability. All of it is off until configured, so development and tests stay quiet.
    # "json" writes one JSON object per log line (for a host's log search); "text" is for people.
    log_format: str = "text"
    log_level: str = "INFO"
    # Name of this deployment in Sentry and Grafana, e.g. "production" or "staging".
    environment: str = "development"
    # Sentry error tracking for the API. Empty turns it off.
    sentry_dsn: str = ""
    # Sentry DSN for the browser app. DSNs are public by design; this one is sent to the web app.
    sentry_dsn_web: str = ""
    # Share of requests traced in Sentry (0 to 1). Errors are always reported.
    sentry_traces_sample_rate: float = Field(default=0.1, ge=0, le=1)
    # OpenTelemetry traces and metrics go out over OTLP/HTTP when this is set, e.g. to
    # Grafana Cloud. Auth goes in OTEL_EXPORTER_OTLP_HEADERS, read by the exporter itself.
    otel_exporter_otlp_endpoint: str = ""

    @model_validator(mode="after")
    def _database_url(self) -> "Settings":
        self.database_url = normalize_database_url(self.database_url)
        return self

    @property
    def persistent_storage(self) -> bool:
        """False for SQLite, whose file lives on the host's (often throwaway) disk."""
        return not self.database_url.startswith("sqlite")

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
