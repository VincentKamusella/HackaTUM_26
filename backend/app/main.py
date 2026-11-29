import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    analysis,
    auth,
    clusters,
    concepts,
    courses,
    dashboard,
    dialog,
    documents,
    exam_practice,
    exercises,
    health,
    learning,
    live,
    lti,
    materials,
    peers,
    pal_voice,
    practice_folders,
    privacy,
    problems,
    questions,
    speech,
    tutor,
    tutor_chats,
    ws,
)
from app.core.config import get_settings
from app.database.connection import SessionLocal, init_db
from app.seed.demo import seed_demo
from app.services.practice_folders import ensure_default_folders
from app.services.speech import warm_up as warm_up_speech

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    if settings.seed_demo:
        async with SessionLocal() as db:
            await seed_demo(db)
    async with SessionLocal() as db:
        await ensure_default_folders(db)
    asyncio.get_running_loop().run_in_executor(None, warm_up_speech)  # load whisper before the first mic click
    yield


app = FastAPI(title=f"{settings.app_name} API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    health.router,
    auth.router,
    courses.router,
    documents.router,
    tutor.router,
    tutor_chats.router,
    questions.router,
    clusters.router,
    dashboard.router,
    materials.router,
    exercises.router,
    exam_practice.router,
    practice_folders.router,
    pal_voice.router,
    concepts.router,
    analysis.router,
    live.router,
    dialog.router,
    learning.router,
    peers.router,
    privacy.router,
    problems.router,
    lti.router,
    speech.router,
):
    app.include_router(router, prefix="/api")
app.include_router(ws.router)
