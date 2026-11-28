from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "LernLoop"
    database_url: str = "postgresql+asyncpg://lernloop:lernloop@localhost:5433/lernloop"
    storage_dir: str = "./storage"
    secret_key: str = "dev-only-secret-key-change-me-in-production"
    token_ttl_hours: int = 24 * 7
    cors_origins: list[str] = ["http://localhost:8080", "http://127.0.0.1:8080"]

    # AI
    anthropic_api_key: str = ""
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "medium"
    embedding_dim: int = 384

    # RAG thresholds (cosine similarity, hashing embeddings)
    retrieval_top_k: int = 5
    retrieval_min_score: float = 0.12
    cluster_threshold: float = 0.3

    seed_demo: bool = True

    # LMS integration (LTI 1.1 basic launch from Moodle / ILIAS)
    lti_consumer_key: str = "lernloop"
    lti_shared_secret: str = ""
    lti_launch_url: str = ""  # set if the public URL differs from what the backend sees

    # Optional mail delivery for the weekly digest (preview works without it)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "lernloop@localhost"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
