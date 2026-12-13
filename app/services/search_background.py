import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_engine
from app.services.search import run_due_searches

SEARCH_INTERVAL_SECONDS = 60
logger = logging.getLogger(__name__)


def run_search_tick(*, now: datetime) -> list[int]:
    engine = get_engine()
    return run_due_searches(lambda: Session(engine), now)


async def search_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.to_thread(run_search_tick, now=datetime.now(UTC))
        except SQLAlchemyError:
            logger.error("Could not load scheduled searches; will retry")
        try:
            await asyncio.wait_for(stop.wait(), timeout=SEARCH_INTERVAL_SECONDS)
        except TimeoutError:
            pass
