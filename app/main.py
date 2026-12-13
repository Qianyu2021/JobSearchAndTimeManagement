import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.db import init_db
from app.routes import router
from app.services.search_background import search_loop


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await asyncio.to_thread(init_db)
    stop = asyncio.Event()
    worker = asyncio.create_task(search_loop(stop))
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
