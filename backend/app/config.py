from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SciDigest"
    app_base_url: str = "http://localhost:8530"
    database_url: str = "sqlite:///./scidigest_local.db"

    # Gemini API
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.1-flash-lite"
    gemini_fallback_models: str = "gemini-3.5-flash-lite,gemini-3.5-flash,gemini-3-flash-preview"
    gemini_max_retries_per_model: int = 2

    # Academic APIs
    academic_contact_email: str = ""
    ncbi_api_key: str = ""
    semantic_scholar_api_key: str = ""
    http_timeout_seconds: float = 25.0

    # Gmail SMTP / Email
    smtp_enabled: bool = True
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_name: str = "SciDigest Curadoria Científica"
    smtp_from_email: str = ""

    # Scheduler & Curation Policy
    scheduler_enabled: bool = True
    scheduler_poll_seconds: int = 120
    default_lead_minutes: int = 30
    strict_verification: bool = True
    max_email_retries: int = 3

    # Abuse protection (anonymous signup + token-only management endpoints)
    subscribe_limit_per_ip_per_hour: int = 5
    max_active_subscriptions_per_email: int = 10
    welcome_emails_per_address_per_day: int = 3
    manual_runs_per_subscription_per_day: int = 5
    test_emails_per_subscription_per_hour: int = 3
    # Double opt-in (only enforced when SMTP is configured, otherwise nobody could confirm)
    require_email_confirmation: bool = True
    unconfirmed_subscription_ttl_days: int = 7
    log_level: str = "INFO"
    enable_api_docs: bool = False

    @field_validator("app_base_url")
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @property
    def cleaned_smtp_password(self) -> str:
        """Gmail App Passwords are often pasted with spaces (xxxx xxxx xxxx xxxx)."""
        return self.smtp_password.replace(" ", "").strip()

    @property
    def effective_from_email(self) -> str:
        return (self.smtp_from_email or self.smtp_username).strip()

    @property
    def gemini_model_candidates(self) -> list[str]:
        """Ordered, deduplicated list of Gemini models (primary + fallbacks)."""
        raw = [self.gemini_model, *(self.gemini_fallback_models or "").split(",")]
        seen: set[str] = set()
        ordered: list[str] = []
        for item in raw:
            name = item.strip()
            if name and name not in seen:
                seen.add(name)
                ordered.append(name)
        return ordered

    @property
    def confirmation_enforced(self) -> bool:
        return bool(self.require_email_confirmation and self.is_smtp_configured)

    @property
    def is_smtp_configured(self) -> bool:
        return bool(
            self.smtp_enabled
            and self.smtp_host
            and self.smtp_username
            and self.cleaned_smtp_password
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
