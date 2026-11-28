from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    keitaro_base_url: str = "https://keitaro-for-tests.etolegko.com"
    keitaro_api_key: str = ""
    database_url: str = "sqlite:///./wrapper.db"
    default_domain_id: int | None = None
    default_group_name: str = "FORTESTS"
    default_source_name: str = "FORTESTS"
    catalog_ttl_seconds: int = 300

    @property
    def api_base(self) -> str:
        return self.keitaro_base_url.rstrip("/") + "/admin_api/v1"

    @property
    def admin_url(self) -> str:
        return self.keitaro_base_url.rstrip("/") + "/admin/"


@lru_cache
def get_settings() -> Settings:
    return Settings()
