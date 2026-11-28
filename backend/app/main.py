import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    auth,
    clusters,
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
    privacy,
    problems,
    questions,
    tutor,
    ws,
)
from app.core.config import get_settings
from app.database.connection import SessionLocal, init_db
from app.seed.demo import seed_demo

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    if settings.seed_demo:
        async with SessionLocal() as db:
            await seed_demo(db)
    yield


app = FastAPI(title=f"{settings.app_name} API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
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
    questions.router,
    clusters.router,
    dashboard.router,
    materials.router,
    exercises.router,
    exam_practice.router,
    live.router,
    dialog.router,
    learning.router,
    peers.router,
    privacy.router,
    problems.router,
    lti.router,
):
    app.include_router(router, prefix="/api")
app.include_router(ws.router)
