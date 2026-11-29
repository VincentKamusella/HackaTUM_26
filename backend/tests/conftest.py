"""Test fixtures. Tests run against a dedicated `<db>_test` Postgres database."""

import os
import shutil

import asyncpg
import pytest

_base_url = os.environ.get("DATABASE_URL", "postgresql+asyncpg://delta:delta@localhost:5433/delta")
_server, _, _db_name = _base_url.rpartition("/")
TEST_DB = f"{_db_name}_test"
os.environ["DATABASE_URL"] = f"{_server}/{TEST_DB}"
os.environ["SEED_DEMO"] = "false"
# Hermetic tests regardless of the local .env: deterministic offline mode, no mail, no LTI secret.
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["OPENAI_API_KEY"] = ""  # no real voice session and no real web research (web_research.lookup) in tests
os.environ["LLM_PROVIDER"] = "offline"  # never call a real model from tests, even with AWS credentials in .env
for _var in (
    "TUTOR_MODEL",
    "ANALYST_MODEL",
    "ASSISTANT_MODEL",
    "RESEARCH_MODEL",
    "DEFAULT_MODEL",
    "OPENROUTER_API_KEY",
    "AWS_BEARER_TOKEN_BEDROCK",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
):
    os.environ.pop(_var, None)  # tests use the built-in model defaults and no real credentials
os.environ["LTI_SHARED_SECRET"] = ""
os.environ["LTI_CONSUMER_KEY"] = "delta"
os.environ["SMTP_HOST"] = ""
os.environ["STORAGE_DIR"] = "/tmp/delta-test-storage"

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.database.connection import SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.seed.demo import seed_demo  # noqa: E402


async def _ensure_database() -> None:
    dsn = _server.replace("postgresql+asyncpg", "postgresql") + "/postgres"
    conn = await asyncpg.connect(dsn)
    try:
        if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB):
            await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
async def database():
    shutil.rmtree(os.environ["STORAGE_DIR"], ignore_errors=True)
    await _ensure_database()
    async with engine.begin() as conn:  # a clean schema, also when tables were renamed or removed
        await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await init_db()
    async with SessionLocal() as db:
        course = await seed_demo(db, with_questions=False)
    yield course
    await engine.dispose()


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def login(client: AsyncClient, username: str, password: str = "demo") -> dict:
    res = await client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


@pytest.fixture
async def prof(client):
    return await login(client, "prof")


@pytest.fixture
async def student(client):
    return await login(client, "anna")


@pytest.fixture
async def student2(client):
    return await login(client, "ben")


@pytest.fixture
def course_id(database):
    return database.id


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from app.core.ratelimit import reset

    reset()


@pytest.fixture
def fake_claude(monkeypatch):
    """Simulate Claude inside the agent harness: `fake_claude(lambda spec, prompt, output: ...)`.

    The responder returns an instance of `output` (or None to force the offline policy). Calls are recorded.
    """
    from app.agents import harness
    from app.services import llm

    calls = []

    def install(responder):
        async def loop(spec, ctx, prompt, output):
            text = prompt if isinstance(prompt, str) else "\n\n".join(b.get("text", "") for b in prompt)
            calls.append(
                {
                    "agent": spec.name,
                    "system": spec.system,
                    "prompt": text,
                    "blocks": prompt,
                    "output": output,
                    "offer_tools": spec.offer_tools,
                    "ctx": ctx,
                }
            )
            return responder(spec, prompt, output)

        monkeypatch.setattr(llm, "enabled", lambda: True)
        monkeypatch.setattr(harness, "_model_loop", loop)
        return calls

    return install
