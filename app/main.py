import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_engine, init_db
from app.models import Profile
from app.routes import router
from app.services.planner_agent import build_user_day_start

logger = logging.getLogger(__name__)
DAY_START_INTERVAL_SECONDS = 60


def run_planner_tick(*, now: datetime) -> None:
    with Session(get_engine()) as session:
        users = list(
            session.scalars(
                select(Profile.user_id).where(
                    Profile.planner_onboarding_status == "complete"
                )
            )
        )
    for user_id in users:
        try:
            build_user_day_start(user_id, now=now)
        except (SQLAlchemyError, ValueError, ZoneInfoNotFoundError):
            logger.error("Could not build a user's day plan; will retry")


async def _planner_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.to_thread(run_planner_tick, now=datetime.now(UTC))
        except SQLAlchemyError:
            logger.error("Could not load planner profiles; will retry")
        try:
            await asyncio.wait_for(stop.wait(), timeout=DAY_START_INTERVAL_SECONDS)
        except TimeoutError:
            pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await asyncio.to_thread(init_db)
    stop = asyncio.Event()
    worker = asyncio.create_task(_planner_loop(stop))
    try:
        yield
    finally:
        stop.set()
        await worker


app = FastAPI(title="JobPilot", lifespan=lifespan)
app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).parent / "static", check_dir=False),
    name="static",
)
app.include_router(router)
