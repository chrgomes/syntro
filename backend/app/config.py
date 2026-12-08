"""Runtime settings, read from environment variables (see .env.example)."""
import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    env: str = os.getenv("APP_ENV", "development")
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./syntro.db")
    secret_key: str = os.getenv("SECRET_KEY", "dev-only-change-me")
    cors_origins: list[str] = field(default_factory=lambda: _list("CORS_ORIGINS", "http://localhost:4200"))
    auto_create_tables: bool = _bool("AUTO_CREATE_TABLES", True)
    trust_proxy: bool = _bool("TRUST_PROXY", False)

    # Admin bootstrap (used by `python -m app.seed`)
    admin_email: str = os.getenv("ADMIN_EMAIL", "")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "")
    token_ttl_minutes: int = int(os.getenv("TOKEN_TTL_MINUTES", "480"))

    # Contact form protection
    min_form_seconds: int = int(os.getenv("MIN_FORM_SECONDS", "3"))
    max_form_age_seconds: int = int(os.getenv("MAX_FORM_AGE_SECONDS", "7200"))
    rate_limit_per_hour: int = int(os.getenv("CONTACT_RATE_LIMIT_PER_HOUR", "5"))
    block_free_email: bool = _bool("BLOCK_FREE_EMAIL", True)

    # Email notifications for new inquiries
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_starttls: bool = _bool("SMTP_STARTTLS", True)
    mail_from: str = os.getenv("MAIL_FROM", "")
    notify_to: list[str] = field(default_factory=lambda: _list("INQUIRY_NOTIFY_TO", ""))

    @property
    def is_production(self) -> bool:
        return self.env == "production"


settings = Settings()

if settings.is_production and settings.secret_key == "dev-only-change-me":
    raise RuntimeError("SECRET_KEY must be set in production")
