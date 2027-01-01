"""Settings, read from environment variables (or a local .env file).

Secrets never live in the repository. Locally they come from `.env` (git-ignored);
on Cloud Run they come from Secret Manager, exposed as environment variables.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]


class Environment(StrEnum):
    DEV = "dev"
    STAGING = "staging"
    PRODUCTION = "production"
    TEST = "test"


def _listed(email: str | None, value: str) -> bool:
    """Whether the email is in a comma-separated list."""
    listed = {e.strip().lower() for e in value.split(",") if e.strip()}
    return bool(email) and email.strip().lower() in listed


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Environment = Environment.DEV
    log_level: str = "INFO"

    # Public address of the app service, e.g. http://localhost:8000 or the Cloud Run URL.
    app_base_url: str = "http://localhost:8000"

    # Public address of the marketing site (e.g. https://getmatics.com), when it is a
    # different host from the app. The app service answers there too, but only for
    # the public pages (home, privacy, terms, support); everything else is sent to
    # APP_BASE_URL. Empty: one host for everything.
    site_base_url: str = ""

    # Public address of the mcp service (the ChatGPT plugin's MCP server), without
    # "/mcp". Locally http://localhost:8001; on Cloud Run the mcp service URL.
    mcp_base_url: str = "http://localhost:8001"

    # AI connections (OAuth for ChatGPT and other MCP clients).
    oauth_access_token_seconds: int = Field(default=3600, ge=60)
    oauth_refresh_token_days: int = Field(default=60, ge=1)
    # Client ID Metadata Documents are fetched from the client's HTTPS URL. Hosts on
    # private networks are refused (SSRF). Tests and local tools may turn that off.
    oauth_cimd_allow_private_hosts: bool = False

    # Postgres. Neon gives postgresql://...; we switch the driver to psycopg 3.
    database_url: SecretStr = SecretStr("postgresql://getmatics:getmatics@localhost:5432/getmatics")

    # WorkOS AuthKit.
    workos_client_id: str = ""
    workos_api_key: SecretStr = SecretStr("")
    workos_api_base_url: str = "https://api.workos.com"

    # Signs the session and OAuth state cookies. At least 32 random characters.
    session_secret: SecretStr = SecretStr("")
    session_max_age_seconds: int = Field(default=7 * 24 * 3600, ge=300)

    # Google OAuth client (Google Cloud console > APIs & Services > Credentials, type
    # "Web application"). Its Cloud project's Google Ads API access level (Explorer,
    # Basic, ...) applies to every call; no developer token is sent.
    google_oauth_client_id: str = ""
    google_oauth_client_secret: SecretStr = SecretStr("")
    google_ads_api_version: str = "v26"
    google_ads_api_base_url: str = "https://googleads.googleapis.com"
    # Explorer access allows 2,880 operations a day per Cloud project. The sync worker
    # stops for the day at this number (raise it after moving to Basic access).
    google_ads_daily_operation_limit: int = Field(default=2880, ge=1)

    # Who may connect Google Analytics and Search Console. Their scopes need Google's
    # verification; until it is granted, live users must not be sent to an unverified
    # consent screen. "" (default): nobody; "all": everyone; otherwise a comma-separated
    # list of getmatics sign-in emails (staging inside the production app, e.g. the
    # owner's account for the verification demo video).
    google_web_access: str = ""

    # Shopify app (Shopify Dev Dashboard > Apps > your app > Settings). Stores connect
    # through OAuth with this app. For pilot stores before Shopify's app review, a
    # single-store (custom distribution) app per store can be listed in
    # SHOPIFY_STORE_APPS as "shop.myshopify.com=client_id:client_secret" entries,
    # separated by commas. Those stores use their own app; all others use this one.
    shopify_client_id: str = ""
    shopify_client_secret: SecretStr = SecretStr("")
    shopify_store_apps: SecretStr = SecretStr("")
    shopify_api_version: str = "2026-10"
    # Level 1 data only: no customer names, emails, phone numbers or addresses.
    shopify_scopes: str = "read_orders,read_all_orders,read_products,read_inventory,read_customers"
    # How often changed orders are fetched once the history is in.
    shopify_order_refresh_minutes: int = Field(default=30, ge=5)

    # Meta Ads (Facebook and Instagram ads): a Business-type Meta app with the
    # "Measure ad performance data with Marketing API" use case. META_CONFIG_ID is a
    # Facebook Login for Business configuration (token type, ad accounts, ads_read);
    # without it the login asks for META_SCOPES directly.
    meta_app_id: str = ""
    meta_app_secret: SecretStr = SecretStr("")
    meta_config_id: str = ""
    meta_scopes: str = "ads_read,business_management"
    meta_api_version: str = "v25.0"
    meta_graph_base_url: str = "https://graph.facebook.com"
    meta_dialog_base_url: str = "https://www.facebook.com"

    # getmatics AI insights, the in-app questions (Gemini API, paid Google AI Studio
    # key). Empty: the app answers only from its built-in questions and points to Claude
    # and ChatGPT.
    # Use a paid key (billing on): free-tier terms let Google use prompts to improve its
    # products, which the privacy page rules out. Only
    # aggregated workspace figures are sent (no customer details).
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.1-flash-lite"
    gemini_api_base_url: str = "https://generativelanguage.googleapis.com"
    # Questions sent to Gemini per workspace per day (caps cost).
    ask_daily_limit_per_workspace: int = Field(default=30, ge=0)

    # Paid plans (getmatics.billing, docs/billing.md). Nothing changes for anyone until
    # BILLING_ACCESS and BILLING_STARTS_ON are both set.
    # BILLING_ACCESS: "" nobody, "all" everyone (only with a live Stripe key), otherwise a
    # comma-separated list of sign-in emails whose organizations get plans, for testing.
    billing_access: str = ""
    # Plans apply from this day (YYYY-MM-DD), so customers can be told about it before.
    billing_starts_on: date | None = None
    # Sign-in emails that always have everything for free (reviewers' sample accounts).
    billing_exempt: str = ""
    # Credits (one per in-app question): each week on the Free plan, and for referring
    # someone who buys a plan.
    free_credits_per_week: int = Field(default=5, ge=0)
    referral_credits: int = Field(default=25, ge=0)
    # sk_test_... (or rk_test_...) while testing, sk_live_... for real payments.
    stripe_secret_key: SecretStr = SecretStr("")
    stripe_webhook_secret: SecretStr = SecretStr("")
    stripe_api_base_url: str = "https://api.stripe.com"

    # Workspaces that connected a Shopify store before paying buy Pro through Shopify
    # (App Store requirement 1.2). SHOPIFY_BILLING=true: real charges, for everyone. Until
    # then those workspaces have everything for free, except for the accounts (sign-in
    # emails) in SHOPIFY_BILLING_TEST, whose charges are always Shopify test charges.
    shopify_billing: bool = False
    shopify_billing_test: str = ""

    # Fernet key(s) that encrypt Google refresh tokens at rest. Comma-separated: the
    # first one encrypts, all of them decrypt (for key rotation). Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    credentials_encryption_key: SecretStr = SecretStr("")

    # ChatGPT plugin directory: the domain verification token OpenAI shows in the
    # plugin submission form. Served as plain text at
    # /.well-known/openai-apps-challenge on the app and mcp services. Not a secret.
    openai_apps_challenge: str = ""

    # Folder with the built Next.js portal (static export), served at "/".
    # A relative path is taken from the backend/ folder. The Docker image sets its own.
    portal_dir: str = "../frontend/out"

    @field_validator("shopify_billing", mode="before")
    @classmethod
    def _blank_flag(cls, value: object) -> object:
        return False if value == "" else value

    @field_validator("billing_starts_on", mode="before")
    @classmethod
    def _blank_date(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("database_url", mode="before")
    @classmethod
    def _use_psycopg_driver(cls, value: object) -> object:
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        if isinstance(raw, str):
            for prefix in ("postgresql://", "postgres://"):
                if raw.startswith(prefix):
                    return "postgresql+psycopg://" + raw[len(prefix) :]
        return raw

    @model_validator(mode="after")
    def _require_secrets_outside_dev(self) -> Settings:
        if self.environment in (Environment.STAGING, Environment.PRODUCTION):
            missing = [
                name
                for name, val in (
                    ("WORKOS_CLIENT_ID", self.workos_client_id),
                    ("WORKOS_API_KEY", self.workos_api_key.get_secret_value()),
                    ("SESSION_SECRET", self.session_secret.get_secret_value()),
                )
                if not val
            ]
            if missing:
                raise ValueError(f"Missing required settings: {', '.join(missing)}")
            if len(self.session_secret.get_secret_value()) < 32:
                raise ValueError("SESSION_SECRET must be at least 32 characters")
        return self

    @property
    def secure_cookies(self) -> bool:
        return self.app_base_url.startswith("https://")

    @property
    def portal_path(self) -> Path:
        path = Path(self.portal_dir)
        if not path.is_absolute():
            path = _BACKEND_DIR / path
        return path.resolve()

    @property
    def auth_callback_url(self) -> str:
        return self.app_base_url.rstrip("/") + "/auth/callback"

    @property
    def oauth_issuer(self) -> str:
        """The authorization server's issuer: the app service's base URL, exactly."""
        return self.app_base_url.rstrip("/")

    @property
    def mcp_resource(self) -> str:
        """The MCP server's canonical resource URL (RFC 8707 / 9728)."""
        return self.mcp_base_url.rstrip("/") + "/mcp"

    @property
    def google_ads_callback_url(self) -> str:
        return self.app_base_url.rstrip("/") + "/integrations/google-ads/callback"

    @property
    def google_web_callback_url(self) -> str:
        """Google Analytics and Search Console connections return here."""
        return self.app_base_url.rstrip("/") + "/integrations/google/callback"

    def google_web_allowed(self, email: str | None) -> bool:
        return self.google_web_access.strip().lower() == "all" or _listed(
            email, self.google_web_access
        )

    @property
    def stripe_livemode(self) -> bool:
        """Whether the Stripe key takes real payments."""
        return "_live_" in self.stripe_secret_key.get_secret_value()

    @property
    def stripe_configured(self) -> bool:
        return bool(
            self.stripe_secret_key.get_secret_value().strip()
            and self.stripe_webhook_secret.get_secret_value().strip()
        )

    @property
    def billing_active(self) -> bool:
        """Whether plans apply to anyone at all."""
        return bool(self.billing_access.strip()) and self.billing_starts_on is not None

    def billing_on_for(self, email: str | None, today: date) -> bool:
        """Whether plans apply to the organizations this person created. "all" counts only
        when real payments work, so customers never meet limits or a test checkout."""
        if self.billing_starts_on is None or today < self.billing_starts_on:
            return False
        if self.billing_access.strip().lower() == "all":
            return self.stripe_livemode and self.stripe_configured
        return _listed(email, self.billing_access)

    def shopify_billing_tests(self, email: str | None) -> bool:
        return _listed(email, self.shopify_billing_test)

    def shopify_billing_for(self, email: str | None) -> bool:
        """Whether this account can pay through Shopify."""
        return self.shopify_billing or self.shopify_billing_tests(email)

    def billing_exempt_for(self, email: str | None) -> bool:
        return _listed(email, self.billing_exempt)

    @property
    def google_ads_missing_settings(self) -> list[str]:
        """Names (never values) of the settings Google Ads still needs."""
        return [
            name
            for name, value in (
                ("GOOGLE_OAUTH_CLIENT_ID", self.google_oauth_client_id.strip()),
                ("GOOGLE_OAUTH_CLIENT_SECRET", self.google_oauth_client_secret.get_secret_value()),
                ("CREDENTIALS_ENCRYPTION_KEY", self.credentials_encryption_key.get_secret_value()),
            )
            if not value.strip()
        ]

    @property
    def google_ads_configured(self) -> bool:
        return not self.google_ads_missing_settings

    @property
    def shopify_callback_url(self) -> str:
        return self.app_base_url.rstrip("/") + "/integrations/shopify/callback"

    @property
    def shopify_missing_settings(self) -> list[str]:
        """Names (never values) of the settings Shopify still needs."""
        has_app = bool(self.shopify_client_id.strip()) and bool(
            self.shopify_client_secret.get_secret_value().strip()
        )
        has_store_apps = bool(self.shopify_store_apps.get_secret_value().strip())
        missing = []
        if not has_app and not has_store_apps:
            missing += ["SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET"]
        if not self.credentials_encryption_key.get_secret_value().strip():
            missing.append("CREDENTIALS_ENCRYPTION_KEY")
        return missing

    @property
    def meta_ads_callback_url(self) -> str:
        return self.app_base_url.rstrip("/") + "/integrations/meta-ads/callback"

    @property
    def meta_ads_missing_settings(self) -> list[str]:
        """Names (never values) of the settings Meta Ads still needs."""
        return [
            name
            for name, value in (
                ("META_APP_ID", self.meta_app_id.strip()),
                ("META_APP_SECRET", self.meta_app_secret.get_secret_value().strip()),
                (
                    "CREDENTIALS_ENCRYPTION_KEY",
                    self.credentials_encryption_key.get_secret_value().strip(),
                ),
            )
            if not value
        ]

    @property
    def meta_ads_configured(self) -> bool:
        return not self.meta_ads_missing_settings

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.get_secret_value().strip())

    @property
    def shopify_configured(self) -> bool:
        return not self.shopify_missing_settings


@lru_cache
def get_settings() -> Settings:
    return Settings()
