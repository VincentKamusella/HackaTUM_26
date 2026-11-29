import json
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Delta"
    database_url: str = "postgresql+asyncpg://delta:delta@localhost:5433/delta"
    storage_dir: str = "./storage"
    secret_key: str = "dev-only-secret-key-change-me-in-production"
    token_ttl_hours: int = 24 * 7
    # Origins allowed to call the API from a browser (comma-separated or JSON list in the env), plus an
    # optional regex for Vercel preview deployments, e.g. https://delta-[a-z0-9-]+\.vercel\.app
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:8080", "http://127.0.0.1:8080"]
    cors_origin_regex: str = ""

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
    # Spoken Study Pal: the browser talks to the OpenAI Realtime API over WebRTC with a short-lived secret
    # minted here; the key itself never leaves the backend. Empty key = the Talk button stays hidden.
    openai_api_key: str = ""
    realtime_model: str = "gpt-realtime-2.1"
    realtime_voice: str = "marin"
    # research agent's web search (OpenAI Responses API with the web_search tool, same OPENAI_API_KEY): what the
    # course material does not cover is looked up on the web, with the sources shown to the student
    web_research_model: str = "gpt-5-mini"

    # RAG thresholds (cosine similarity, hashing embeddings)
    # The chatbot gets the whole knowledge base as context when it fits this many characters (about 4 per
    # token); a larger course is given as table of contents plus the pages closest to the question.
    tutor_context_chars: int = 120_000
    retrieval_top_k: int = 5
    retrieval_min_score: float = 0.12
    cluster_threshold: float = 0.3

    seed_demo: bool = True

    # LMS integration (LTI 1.1 basic launch from Moodle / ILIAS)
    lti_consumer_key: str = "delta"
    lti_shared_secret: str = ""
    lti_launch_url: str = ""  # set if the public URL differs from what the backend sees

    # Optional mail delivery for the weekly digest (preview works without it)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "delta@localhost"

    @field_validator("database_url")
    @classmethod
    def _asyncpg_url(cls, url: str) -> str:
        """Hosted Postgres (Railway, Neon, ...) hands out postgres:// URLs; the app needs the asyncpg driver."""
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+asyncpg://" + url[len(prefix) :]
        return url

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if value.startswith("["):
                return json.loads(value)
            return [o.strip().rstrip("/") for o in value.split(",") if o.strip()]
        return value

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
