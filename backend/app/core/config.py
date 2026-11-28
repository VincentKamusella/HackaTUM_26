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

    # AI. Provider "auto": Amazon Bedrock if AWS credentials are found, else the Claude API if
    # ANTHROPIC_API_KEY is set, else offline. "bedrock", "anthropic" or "offline" force one.
    llm_provider: str = "auto"
    anthropic_api_key: str = ""
    # Claude Platform on AWS: a key starting with "aws-external-anthropic-api-key-" (short-term, max 12 h)
    # needs the workspace ID; the region is read from the key if AWS_REGION is not set.
    anthropic_aws_workspace_id: str = ""
    llm_model: str = "claude-opus-5-5"  # Claude API model (all agents) when the provider is "anthropic"
    llm_effort: str = "medium"

    # Amazon Bedrock: one model per agent (inference profile IDs; eu-west-1 needs eu./global. profiles)
    aws_region: str = ""  # Bedrock uses eu-west-1 if empty; the Claude Platform on AWS key carries its own region
    tutor_model: str = "global.openai.gpt-6.2-sol"  # the student chatbot
    analyst_model: str = "eu.anthropic.claude-opus-5-5"  # analysing agent and exam grader
    assistant_model: str = "eu.anthropic.claude-opus-5-5"  # teaching-assistant agent
    research_model: str = "openrouter:anthropic/claude-opus-5.5"  # research agent (via OpenRouter)
    default_model: str = "eu.anthropic.claude-opus-5-5"  # verifier and study tools
    # Any *_MODEL may instead be "openrouter:<model id>" (e.g. openrouter:anthropic/claude-opus-5.5);
    # without OPENROUTER_API_KEY such a role falls back to DEFAULT_MODEL.
    openrouter_api_key: str = ""
    embedding_dim: int = 384
    stt_model: str = "base"  # faster-whisper model for the mic buttons (tiny | base | small)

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
    def anthropic_enabled(self) -> bool:
        """A usable Claude API (or Claude Platform on AWS) key."""
        key = self.anthropic_api_key.strip()
        if key.startswith("aws-external-anthropic-api-key-"):  # Claude Platform on AWS also needs the workspace
            return bool(self.anthropic_aws_workspace_id)
        return bool(key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
