from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> repository root
ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Like a zod schema for env vars: values are read from .env and type-checked."""

    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    postgres_password: str  # no default: startup fails if it is missing
    postgres_port: int = 5433

    docs_dir: Path = ROOT / "data/next.js/docs"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # Retrieval settings. The defaults are chosen from evals/results.
    chunk_tokens: int = 350
    hybrid: bool = True
    rerank: bool = True

    anthropic_api_key: str = ""
    claude_model: str = "claude-sonnet-5-6"
    claude_effort: str = "low"
    price_input_per_mtok: float = 2.0
    price_output_per_mtok: float = 10.0

    rate_limit_per_minute: int = 20


settings = Settings()
