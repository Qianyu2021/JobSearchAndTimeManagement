from fastapi import APIRouter

from app.routes import chat, jobs

router = APIRouter()
router.include_router(jobs.router)
router.include_router(chat.router)
