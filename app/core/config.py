from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BeforeValidator, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


def bootstrap_enabled(value):
    return value is True or value == "true"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str | None = Field(default=None, repr=False)
    public_origin: str = "http://localhost:8000"
    session_hours: int = Field(12, ge=1, le=168)
    port: int = Field(8000, ge=1, le=65535)
    app_timezone: str = "America/Mexico_City"
    admin_bootstrap_enabled: Annotated[bool, BeforeValidator(bootstrap_enabled)] = False
    admin_username: str = "administrador"
    admin_password: SecretStr | None = Field(default=None, repr=False, exclude=True)

    @model_validator(mode="after")
    def validate_deployment(self):
        origin = urlsplit(self.public_origin)
        if (
            origin.scheme not in {"http", "https"} or not origin.hostname
            or origin.username is not None
            or self.public_origin != f"{origin.scheme}://{origin.netloc}"
        ):
            raise ValueError("PUBLIC_ORIGIN debe ser un origen exacto")
        ZoneInfo(self.app_timezone)
        if self.app_env == "production" and (origin.scheme != "https" or not self.database_url):
            raise ValueError("Producción requiere HTTPS y DATABASE_URL")
        if self.database_url:
            self.database_url = self.database_url.replace("postgres://", "postgresql://", 1)
            url = make_url(self.database_url)
            if url.drivername == "postgresql":
                url = url.set(drivername="postgresql+psycopg")
            if url.drivername != "postgresql+psycopg" and not (
                self.app_env == "test" and url.get_backend_name() == "sqlite"
            ):
                raise ValueError("DATABASE_URL debe usar PostgreSQL y psycopg")
            self.database_url = url.render_as_string(hide_password=False)
        return self

    @property
    def secure_cookie(self):
        return self.public_origin.startswith("https://")

    @property
    def cookie_name(self):
        return "__Host-session" if self.secure_cookie else "session"
