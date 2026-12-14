from fastapi import APIRouter

from app.routes import chat, jobs, planning, resumes, twenty_fifth, workspace

router = APIRouter()
router.include_router(jobs.router)
router.include_router(chat.router)
router.include_router(planning.router)
router.include_router(resumes.router)
router.include_router(workspace.router)
router.include_router(twenty_fifth.router)
