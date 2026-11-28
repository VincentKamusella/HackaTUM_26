from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.models import Base

# Columns added after the first release; idempotent, run on every start.
MIGRATIONS = (
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS in_knowledge_base BOOLEAN NOT NULL DEFAULT true",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS visible_to_students BOOLEAN NOT NULL DEFAULT true",
    "ALTER TABLE concept_states ADD COLUMN IF NOT EXISTS self_rating VARCHAR(16)",
    "ALTER TABLE concept_states ADD COLUMN IF NOT EXISTS self_rated_at TIMESTAMP WITH TIME ZONE",
    "ALTER TABLE concept_nodes ADD COLUMN IF NOT EXISTS explanation JSON NOT NULL DEFAULT '{}'",
)

engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
        for statement in MIGRATIONS:  # create_all never adds columns to existing tables
            await conn.execute(text(statement))


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
