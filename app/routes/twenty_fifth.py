from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, StrictBool

from app.routes.common import CurrentUser, render, require_csrf
from app.services import twenty_fifth as hour
from app.ui_fixtures import DEMO_DATE

router = APIRouter()


@router.get("/api/25th", name="twenty_fifth_state")
def state(user: CurrentUser):
    return hour.mission(DEMO_DATE)


@router.post("/api/25th/approve", dependencies=[Depends(require_csrf)])
def approve(user: CurrentUser):
    try:
        result = hour.approve()
    except hour.BoardError as exc:
        raise HTTPException(502, f"Vercel Board: {exc}") from exc
    return {**result, "mission": hour.mission(DEMO_DATE)}


class Twist(BaseModel):
    on: StrictBool


@router.post("/api/25th/plot-twist", dependencies=[Depends(require_csrf)])
def plot_twist(payload: Twist, user: CurrentUser):
    hour.plot_twist(payload.on)
    return hour.mission(DEMO_DATE)


@router.post("/api/25th/reset", dependencies=[Depends(require_csrf)])
def reset(user: CurrentUser):
    hour.reset_view()
    return hour.mission(DEMO_DATE)


@router.get("/25th/artifact/{att_id}", name="twenty_fifth_artifact")
def artifact(att_id: str, user: CurrentUser):
    ids = list(hour.load_state()["board"].values())
    try:
        path, media = hour.download_attachment(att_id, ids)
    except hour.BoardError as exc:
        raise HTTPException(404, str(exc)) from exc
    headers = {"Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'"}
    return FileResponse(path, media_type=media if media != "application/octet-stream" else "text/plain", headers=headers)


@router.get("/25th/black-box/{task_id}", response_class=HTMLResponse, name="black_box")
def black_box(request: Request, task_id: str, user: CurrentUser):
    if task_id not in hour.load_state()["board"].values():
        raise HTTPException(404, "Not a tracked Board task")
    return render(
        request, user, "black_box.html", "The Black Box",
        status=hour.lane_status(task_id), scope=hour.SCOPE, channel=hour.CHANNEL,
    )
