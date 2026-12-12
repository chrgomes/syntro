"""Runtime settings, read from environment variables (see .env.example).

For running on your own computer, the same variables can live in `backend/.env`;
it is read at start-up, and real environment variables still win.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_env_file(path: Path) -> None:
    """Minimal KEY=VALUE reader (no extra dependency). Ignores blanks and # comments."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


_load_env_file(Path(os.getenv("SYNTRO_ENV_FILE", Path(__file__).resolve().parent.parent / ".env")))


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    env: str = os.getenv("APP_ENV", "development")
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./syntro.db")
    secret_key: str = os.getenv("SECRET_KEY", "dev-only-change-me")
    # Earlier SECRET_KEYs, newest first, while changing to a new one (see README, "Changing SECRET_KEY")
    previous_secret_keys: list[str] = field(default_factory=lambda: _list("SECRET_KEY_PREVIOUS", ""))
    cors_origins: list[str] = field(default_factory=lambda: _list("CORS_ORIGINS", "http://localhost:4200"))
    auto_create_tables: bool = _bool("AUTO_CREATE_TABLES", True)
    trust_proxy: bool = _bool("TRUST_PROXY", False)

    # Admin bootstrap (used by `python -m app.seed`)
    admin_email: str = os.getenv("ADMIN_EMAIL", "")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "")
    token_ttl_minutes: int = int(os.getenv("TOKEN_TTL_MINUTES", "480"))
    # A session ends after this long with nobody using it (0: never); TOKEN_TTL_MINUTES is the most it lasts
    idle_timeout_minutes: int = max(0, int(os.getenv("IDLE_TIMEOUT_MINUTES", "30")))
    # Wrong passwords in a row before the account locks for a while (each further lock lasts twice as long)
    lockout_after: int = max(3, int(os.getenv("LOCKOUT_AFTER", "10")))
    lockout_minutes: int = max(1, int(os.getenv("LOCKOUT_MINUTES", "15")))
    # Requests larger than this are refused before they're read (uploads have their own, higher limits)
    max_body_bytes: int = int(os.getenv("MAX_BODY_BYTES", str(1024 * 1024)))
    audit_keep_days: int = max(30, int(os.getenv("AUDIT_KEEP_DAYS", "365")))
    # Where the site runs, for links in emails (password reset)
    site_url: str = os.getenv("SITE_URL", "http://localhost:4200").rstrip("/")
    reset_ttl_minutes: int = int(os.getenv("RESET_TTL_MINUTES", "30"))

    # Contact form protection
    min_form_seconds: int = int(os.getenv("MIN_FORM_SECONDS", "3"))
    max_form_age_seconds: int = int(os.getenv("MAX_FORM_AGE_SECONDS", "7200"))
    rate_limit_per_hour: int = int(os.getenv("CONTACT_RATE_LIMIT_PER_HOUR", "5"))
    block_free_email: bool = _bool("BLOCK_FREE_EMAIL", True)

    # Market data for the Predictor and market dashboard: yahoo (default) or fake (offline)
    market_data_provider: str = os.getenv("MARKET_DATA_PROVIDER", "yahoo").strip().lower()
    # Benchmarks shown across the top of the market dashboard
    market_benchmarks: list[str] = field(default_factory=lambda: _list("MARKET_BENCHMARKS", "SPY,QQQ,IWM"))

    # Email notifications for new inquiries
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_starttls: bool = _bool("SMTP_STARTTLS", True)
    mail_from: str = os.getenv("MAIL_FROM", "")
    notify_to: list[str] = field(default_factory=lambda: _list("INQUIRY_NOTIFY_TO", ""))
    # Price alerts and paper orders: checked in the background while the API runs
    scheduler_enabled: bool = _bool("SCHEDULER_ENABLED", True)
    scheduler_interval: int = max(60, int(os.getenv("SCHEDULER_INTERVAL_SECONDS", "300")))
    # Email each check's new notifications (needs SMTP); defaults to INQUIRY_NOTIFY_TO
    alert_email: bool = _bool("ALERT_EMAIL", True)
    alert_notify_to: list[str] = field(default_factory=lambda: _list("ALERT_NOTIFY_TO", os.getenv("INQUIRY_NOTIFY_TO", "")))

    @property
    def is_production(self) -> bool:
        return self.env == "production"


settings = Settings()

MIN_SECRET_LENGTH = 32

if settings.is_production:
    if settings.secret_key == "dev-only-change-me":
        raise RuntimeError("SECRET_KEY must be set in production")
    if len(settings.secret_key) < MIN_SECRET_LENGTH or len(set(settings.secret_key)) < 10:
        raise RuntimeError(f"SECRET_KEY must be at least {MIN_SECRET_LENGTH} random characters in production. Make one "
                           "with: python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
