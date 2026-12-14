"""THE 25TH HOUR: split a day's work between the human and AI agents.

Planning reuses the deterministic engine in ``app.services.planner``. Delegated work is
coordinated through a real Vercel Board channel via the official ``vercel board`` CLI,
always called with fixed argument lists (never a shell string) so task text cannot
inject commands. Board credentials stay in the server-side CLI login.
"""

import json
import os
import re
import subprocess
import threading
import time as clock
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app.services.planner import (
    Availability,
    Block,
    PlanTask,
    build_day,
    wall_time_to_utc,
)

CHANNEL = "25th-hour"
SCOPE = os.environ.get("BOARD_SCOPE", "hackathon-6ec2")
STORE = Path(os.environ.get("TWENTYFIFTH_STORE", Path(__file__).parents[2] / "data" / "25th.json"))
TIMEZONE = "America/Los_Angeles"
GAP = 5
WINDOW = ("18:00", "20:00")  # Illustrative 120-minute evening of human time.
PLOT_TWIST_MINUTES = 30
# Deployed (serverless) copies have no Board CLI or login: they serve a read-only export of
# the real Board threads, made locally by scripts/snapshot_board.py, and say so in the UI.
SNAPSHOT_DIR = Path(__file__).parents[1] / "board_snapshot"
SNAPSHOT = os.environ.get("BOARD_MODE") == "snapshot"
ATTACHMENT_ID = re.compile(r"^att_[0-9a-f-]{36}$")
TASK_ID = re.compile(r"^msg_[0-9a-f-]{36}_\d+$")

HUMAN, AGENT, HYBRID = "human", "agent", "hybrid"

# Keyword rules, checked in order. Human-only signals win: delegation must never take away
# practice, interviews, decisions, personal commitments or final approval.
RULES = (
    (HUMAN, ("practice", "interview", "rehearsal", "decide", "decision", "approve",
             "review", "personal", "sign off")),
    (HYBRID, ("resume", "résumé", "cover letter", "application")),
    (AGENT, ("search", "verify", "research", "prepare", "draft", "build", "collect",
             "summarize", "set up", "environment")),
)
REASONS = {
    HUMAN: "Needs you: learning, judgement or approval cannot be delegated.",
    HYBRID: "AI drafts it; you verify and approve before anything is used.",
    AGENT: "Production work an agent can do and an inspector can check.",
}


@dataclass(frozen=True)
class DemoTask:
    key: str
    title: str
    minutes: int
    priority: int
    deliverable: str = ""
    night: bool = False  # Safe for the unattended night-shift worker (no personal data).


# ILLUSTRATIVE seed backlog (section 5 of the brief); labelled as such in the UI.
DEMO_TASKS = (
    DemoTask("search", "Search and verify job opportunities", 75, 6,
             "Shortlist of verified, still-open listings with source links"),
    DemoTask("resume", "Tailor a résumé", 60, 5,
             "Tailored résumé draft with requirement-to-evidence table"),
    DemoTask("setup", "Prepare a practical learning environment", 120, 4,
             "Offline SQL practice kit: dataset, exercises, checked answers"),
    DemoTask("flashcards", "Build SQL window-function flashcards", 45, 4,
             "Offline HTML flashcard deck with answers", night=True),
    DemoTask("star", "Draft a STAR answer worksheet", 40, 4,
             "Offline HTML worksheet with STAR prompts and a worked generic example", night=True),
    DemoTask("sysdesign", "Build a 7-day system design study plan", 50, 4,
             "Offline HTML day-by-day study plan with practice prompts", night=True),
    DemoTask("companies", "Research checklist for target companies", 30, 4,
             "Offline HTML checklist of what to verify about an employer", night=True),
    DemoTask("practice", "Hands-on skill practice", 55, 3),
    DemoTask("mock", "Mock interview with a mentor", 45, 1),
    DemoTask("rehearsal", "Interview rehearsal", 35, 1),
    DemoTask("review", "Review final outputs", 15, 2),
)

# A lifecycle that already ran end to end on the shared board before this UI existed.
SEEDED_LINKS = {"setup": "msg_73cfa092-821f-4734-9c89-cf231ee38c98_1"}


def classify(title: str) -> str:
    lowered = title.lower()
    for lane, words in RULES:
        if any(word in lowered for word in words):
            return lane
    return HUMAN  # Unknown work stays with the person.


# ---------------------------------------------------------------- persistence

_lock = threading.Lock()


def load_state() -> dict:
    try:
        state = json.loads(STORE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        state = {}
    state.setdefault("approved", False)
    state.setdefault("plot_twist", False)
    state.setdefault("board", dict(SEEDED_LINKS))
    if SNAPSHOT:
        state["board"] = snapshot_index()["board"]
    state.setdefault("events", [])
    return state


def save_state(state: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(STORE)


def _event(state: dict, text: str) -> None:
    state["events"].append({"at": datetime.now(UTC).isoformat(), "by": "app", "text": text})


# ---------------------------------------------------------------- scheduling


def _window(day: date, minutes_lost: int = 0) -> Availability:
    zone = ZoneInfo(TIMEZONE)
    start = wall_time_to_utc(day, time.fromisoformat(WINDOW[0]), zone)
    end = wall_time_to_utc(day, time.fromisoformat(WINDOW[1]), zone)

    return Availability((Block(start + timedelta(minutes=minutes_lost), end),), (), ())


def _plan(day: date, tasks, minutes_lost: int = 0):
    plan_tasks = [
        PlanTask(t.title, t.minutes, id=i, priority=t.priority, day=day)
        for i, t in enumerate(tasks)
    ]
    plan = build_day(day, TIMEZONE, _window(day, minutes_lost), plan_tasks, gap_minutes=GAP)
    zone = ZoneInfo(TIMEZONE)
    by_id = {i: t for i, t in enumerate(tasks)}
    return {
        "scheduled": [
            {
                "key": by_id[p.id].key,
                "title": p.title,
                "minutes": p.minutes,
                "start": p.slot.start.astimezone(zone).strftime("%H:%M"),
                "end": p.slot.end.astimezone(zone).strftime("%H:%M"),
            }
            for p in plan.scheduled
        ],
        "unscheduled": [
            {"key": by_id[p.id].key, "title": p.title, "minutes": p.minutes}
            for p in plan.unscheduled
        ],
    }


# ---------------------------------------------------------------- Vercel Board adapter


class BoardError(RuntimeError):
    pass


def snapshot_index() -> dict:
    return json.loads((SNAPSHOT_DIR / "index.json").read_text())


def _board(*args: str, timeout: int = 30) -> str:
    if SNAPSHOT:
        raise BoardError(
            "This deployment shows a read-only Vercel Board snapshot. Delegation creates "
            "real Board tasks only from the local app with an authenticated Board CLI."
        )
    cmd = ["vercel", "board", *args, "--scope", SCOPE]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BoardError(f"Board CLI unavailable: {exc}") from exc
    if done.returncode != 0:
        raise BoardError((done.stdout + done.stderr).strip()[:400] or "Board CLI failed")
    return done.stdout


_cache: dict[str, tuple[float, dict]] = {}


def read_task(task_id: str, *, max_age: float = 8.0) -> dict:
    if not TASK_ID.match(task_id):
        raise BoardError("Not a Board task ID")
    hit = _cache.get(task_id)
    if hit and clock.monotonic() - hit[0] < max_age:
        return hit[1]
    if SNAPSHOT:
        return json.loads((SNAPSHOT_DIR / f"{task_id}.json").read_text())
    data = json.loads(_board("read", task_id, "--json"))
    _cache[task_id] = (clock.monotonic(), data)
    return data


def create_task(task: DemoTask) -> str:
    """Create one Board task as the planner. The idempotency key makes retries safe."""
    brief = (
        f"{task.title}. Ref: 25th-hour/{task.key}. Estimated human effort: {task.minutes} "
        f"minutes. Priority: today. Expected deliverable: {task.deliverable}. Acceptance: "
        "the deliverable exists, opens offline, uses only the supplied redacted context, "
        "invents no experience, company facts or credentials, and lists its sources. "
        "Human review required before any use; nothing is sent or applied for. "
        "Context: redacted candidate profile, illustrative demo data, no personal data."
    )
    if task.night:
        brief = (
            f"{task.title}. Ref: 25th-hour/{task.key}. Estimated human effort: {task.minutes} "
            f"minutes. Expected deliverable: {task.deliverable}, as one self-contained "
            "index.html that opens offline. Acceptance: file exists and renders, no external "
            "URLs, no personal data, generic content only, includes the task topic. "
            "Inspector verifies before morning review; the human reviews it in the morning."
        )
    labels = ["--label", f"ref={task.key}"] + (["--label", "night=1"] if task.night else [])
    out = _board(
        "tasks", "create", CHANNEL, brief, "--as", "planner", *labels,
        "--idempotency-key", f"25th-hour-{task.key}-v1",
    )
    found = re.search(r"msg_[0-9a-f-]{36}_\d+", out)
    if not found:
        raise BoardError("Board did not return a task ID")
    return found.group(0)


STATE_LABELS = {
    "ready": ("Queued", "queued"),
    "waiting": ("Queued", "queued"),
    "claimed": ("Executing", "executing"),
    "blocked": ("Blocked", "failed"),
    "failed": ("Failed", "failed"),
    "canceled": ("Canceled", "failed"),
}
FACTORY_SECONDS = re.compile(r"Factory reported ([\d.]+) s")
FACTORY_SESSION = re.compile(r"Factory Droid session ([0-9a-f-]{36})")


def lane_status(task_id: str) -> dict:
    """Summarise one Board thread honestly: state comes only from the Board."""
    try:
        data = read_task(task_id)
    except (BoardError, json.JSONDecodeError) as exc:
        return {"id": task_id, "label": "Board unreachable", "css": "failed", "error": str(exc)}
    root = data["message"]
    task = root.get("task") or {}
    replies = data.get("replies", [])
    events = [{"at": root["createdAt"], "by": root["author"]["name"], "text": "Created task"}]
    attachments, factory_seconds, session = [], None, None
    for reply in replies:
        events.append({"at": reply["createdAt"], "by": reply["author"]["name"], "text": reply["text"]})
        for att in reply.get("attachments", []):
            attachments.append({**att, "by": reply["author"]["name"]})
        if m := FACTORY_SECONDS.search(reply["text"]):
            factory_seconds = float(m.group(1))
        if m := FACTORY_SESSION.search(reply["text"]):
            session = m.group(1)
    state = task.get("state", "unknown")
    claim = task.get("claim") or {}
    holder = (claim.get("by") or "").rsplit("+", 1)[-1] if claim else None
    by_inspector = any(r["author"]["name"] == "inspector" for r in replies)
    if state == "completed":
        label, css = ("Verified", "verified") if by_inspector else ("Completed (unverified)", "failed")
    elif state == "claimed" and holder == "inspector":
        label, css = "Awaiting verification", "verifying"
    elif state == "claimed":
        label, css = ("Executing" if attachments == [] else "Handed off"), "executing"
    else:
        label, css = STATE_LABELS.get(state, (state.title(), "queued"))
    if state == "completed":
        events.append({"at": None, "by": "inspector", "text": f"Completed: {task.get('result')}"})
    return {
        "id": task_id,
        "state": state,
        "label": label,
        "css": css,
        "holder": holder,
        "brief": root["text"],
        "result": task.get("result"),
        "reason": task.get("reason"),
        "attachments": attachments,
        "factory_seconds": factory_seconds,
        "factory_session": session,
        "events": events,
        "verified": label == "Verified",
    }


def download_attachment(att_id: str, task_ids: list[str]) -> tuple[Path, str]:
    """Fetch an attachment, but only one that belongs to a task this app tracks."""
    if not ATTACHMENT_ID.match(att_id):
        raise BoardError("Not an attachment ID")
    for tid in task_ids:
        for att in lane_status(tid).get("attachments", []):
            if att.get("id") == att_id:
                if SNAPSHOT:
                    target = SNAPSHOT_DIR / "artifacts" / att_id / Path(att["name"]).name
                    return target, att.get("type") or "application/octet-stream"
                cache = STORE.parent / "artifacts" / att_id
                cache.mkdir(parents=True, exist_ok=True)
                target = cache / Path(att["name"]).name
                if not target.exists():
                    _board("download", att_id, str(target))
                return target, att.get("type") or "application/octet-stream"
    raise BoardError("Attachment is not part of a tracked task")


# ---------------------------------------------------------------- the whole picture


def mission(day: date, *, refresh_board: bool = True) -> dict:
    state = load_state()
    tasks = [
        {**t.__dict__, "lane": classify(t.title), "why": REASONS[classify(t.title)]}
        for t in DEMO_TASKS
    ]
    delegated = [t for t in tasks if t["lane"] in (AGENT, HYBRID)]
    human = [t for t in DEMO_TASKS if classify(t.title) == HUMAN]
    available = 120 - (PLOT_TWIST_MINUTES if state["plot_twist"] else 0)
    before = _plan(day, DEMO_TASKS)
    after = _plan(day, human, PLOT_TWIST_MINUTES if state["plot_twist"] else 0)

    if refresh_board:
        from concurrent.futures import ThreadPoolExecutor

        ids = [state["board"][t["key"]] for t in delegated if t["key"] in state["board"]]
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda tid: lane_status(tid), ids))
    lanes = []
    for t in delegated:
        tid = state["board"].get(t["key"])
        status = lane_status(tid) if (tid and refresh_board) else None
        if status is None:
            status = {"label": "Proposed" if not tid else "Queued", "css": "proposed"}
        lanes.append({**t, "board_id": tid, "status": status})

    total = sum(t.minutes for t in DEMO_TASKS)
    delegated_minutes = sum(t["minutes"] for t in delegated)
    verified = [lane for lane in lanes if lane["status"].get("verified")]
    factory = [lane["status"]["factory_seconds"] for lane in verified if lane["status"].get("factory_seconds")]
    events = [e for lane in lanes for e in lane["status"].get("events", [])] + state["events"]
    events.sort(key=lambda e: e["at"] or "9999")
    return {
        "approved": state["approved"],
        "snapshot": snapshot_index()["taken_at"] if SNAPSHOT else None,
        "plot_twist": state["plot_twist"],
        "tasks": tasks,
        "before": before,
        "after": after,
        "lanes": lanes,
        "events": events,
        "available": available,
        "metrics": {
            "total": total,
            "delegated": delegated_minutes,
            "human": total - delegated_minutes,
            "available": available,
            "overdraft": max(0, total - 120),
            "review": sum(t.minutes for t in DEMO_TASKS if t.key == "review"),
            "verified_count": len(verified),
            "verified_minutes": sum(lane["minutes"] for lane in verified),
            "factory_seconds": sum(factory) if factory else None,
            "unscheduled": sum(t["minutes"] for t in after["unscheduled"]),
            "in_flight": sum(1 for lane in lanes if lane["status"]["css"] in ("queued", "executing", "verifying")),
        },
    }


def approve() -> dict:
    """Create Board tasks for every delegatable task that has none yet."""
    with _lock:
        state = load_state()
        created = []
        for t in DEMO_TASKS:
            if classify(t.title) == HUMAN or t.key in state["board"]:
                continue
            state["board"][t.key] = create_task(t)
            created.append(t.key)
            save_state(state)
        state["approved"] = True
        _event(state, f"Delegation approved; planner created {len(created)} Board task(s)"
               if created else "Delegation approved; Board tasks already existed")
        _event(state, "Human calendar replanned with the existing scheduler")
        save_state(state)
    return {"created": created, "board": state["board"]}


def plot_twist(on: bool) -> None:
    with _lock:
        state = load_state()
        state["plot_twist"] = on
        _event(state, f"Plot twist: {'lost' if on else 'regained'} {PLOT_TWIST_MINUTES} minutes; day replanned")
        save_state(state)


def reset_view() -> None:
    """Forget approval and the plot twist. Board tasks and their IDs are kept."""
    with _lock:
        state = load_state()
        state["approved"] = False
        state["plot_twist"] = False
        save_state(state)
