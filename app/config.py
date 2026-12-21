from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache
from urllib.parse import quote_plus


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM
    anthropic_api_key: str

    # Embeddings: "voyage" (semantic, needs a key) or "hash" (offline, no key)
    embedding_provider: str = "voyage"
    voyage_api_key: str = ""
    embedding_model: str = "voyage-large-2"
    embedding_dim: int = 1536

    # SQL Server
    sqlserver_host: str
    sqlserver_port: int = 1433
    sqlserver_database: str
    sqlserver_username: str
    sqlserver_password: str
    sqlserver_driver: str = "ODBC Driver 18 for SQL Server"
    sqlserver_row_cap: int = 10000
    sqlserver_timeout: int = 30

    # Postgres
    postgres_dsn: str

    # Redis
    redis_url: str = "redis://redis:6379/0"
    cache_ttl: int = 300

    # App
    log_level: str = "INFO"
    sql_gen_model: str = "claude-sonnet-4-5"
    classifier_model: str = "claude-haiku-4-5-20251001"
    narrator_model: str = "claude-haiku-4-5-20251001"
    schema_top_k: int = 10
    fewshot_top_k: int = 5

    @property
    def sqlserver_connection_string(self) -> str:
        return (
            f"mssql+pyodbc://{quote_plus(self.sqlserver_username)}:{quote_plus(self.sqlserver_password)}"
            f"@{self.sqlserver_host}:{self.sqlserver_port}/{self.sqlserver_database}"
            f"?driver={self.sqlserver_driver.replace(' ', '+')}"
            f"&TrustServerCertificate=yes"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
