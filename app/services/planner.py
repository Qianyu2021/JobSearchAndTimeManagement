from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MINUTE = timedelta(minutes=1)
EARLIEST = datetime.min.replace(tzinfo=UTC)
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WallBlocks = Sequence[Sequence[str]]


class PlanError(ValueError):
    pass


@dataclass(frozen=True, order=True)
class Block:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class Availability:
    work: tuple[Block, ...]
    study: tuple[Block, ...]
    commitments: tuple[Block, ...]


@dataclass(frozen=True)
class Override:
    hours: WallBlocks | None = None
    study: WallBlocks | None = None
    commitments: WallBlocks = ()


@dataclass(frozen=True)
class PlanTask:
    title: str
    minutes: int
    kind: str = "work"
    id: int | None = None
    priority: int = 0
    deadline: date | None = None
    day: date | None = None
    created_at: datetime = EARLIEST
    done: bool = False
    carry_over_count: int = 0
    slot: Block | None = None
    preferred_start: time | None = None
    study_session_id: int | None = None
    job_id: int | None = None
    actual_minutes: int | None = None


@dataclass(frozen=True)
class SessionQueue:
    plan_id: int
    tasks: tuple[PlanTask, ...]
    deadline: date | None = None
    interview: bool = False


@dataclass(frozen=True)
class DayPlan:
    day: date
    timezone: str
    availability: Availability
    scheduled: tuple[PlanTask, ...]
    unscheduled: tuple[PlanTask, ...]


def wall_time_to_utc(day: date, local_time: time, zone: ZoneInfo) -> datetime:
    # Use the first occurrence of a repeated time and clamp skipped times to the gap's end.
    wall = datetime.combine(day, local_time)
    while True:
        candidate = wall.replace(tzinfo=zone, fold=0).astimezone(UTC)
        if candidate.astimezone(zone).replace(tzinfo=None) == wall:
            return candidate
        wall += MINUTE


def local_today(zone: str, *, now: datetime) -> date:
    if now.utcoffset() is None:
        raise ValueError("Clock must return an aware timestamp")
    return now.astimezone(ZoneInfo(zone)).date()


def _merge(blocks: Iterable[Block]) -> tuple[Block, ...]:
    merged: list[Block] = []
    for block in sorted(blocks):
        if block.end <= block.start:
            continue
        if merged and block.start <= merged[-1].end:
            previous = merged.pop()
            block = Block(previous.start, max(previous.end, block.end))
        merged.append(block)
    return tuple(merged)


def _subtract(
    blocks: Iterable[Block], exclusions: Iterable[Block]
) -> tuple[Block, ...]:
    result = tuple(blocks)
    for exclusion in _merge(exclusions):
        remaining = []
        for block in result:
            if exclusion.start >= block.end or exclusion.end <= block.start:
                remaining.append(block)
                continue
            if block.start < exclusion.start:
                remaining.append(Block(block.start, exclusion.start))
            if block.end > exclusion.end:
                remaining.append(Block(exclusion.end, block.end))
        result = tuple(remaining)
    return result


def _wall_blocks(day: date, zone: ZoneInfo, pairs: WallBlocks) -> tuple[Block, ...]:
    def point(value: str) -> datetime:
        if value == "24:00":
            return wall_time_to_utc(day + timedelta(days=1), time.min, zone)
        return wall_time_to_utc(day, time.fromisoformat(value), zone)

    return _merge(Block(point(start), point(end)) for start, end in pairs)


def free_time(
    day: date,
    timezone: str,
    hours: Mapping[str, WallBlocks],
    study: Mapping[str, WallBlocks],
    commitments: Mapping[str, WallBlocks],
    override: Override = Override(),
) -> Availability:
    zone = ZoneInfo(timezone)
    weekday = WEEKDAYS[day.weekday()]
    free = _wall_blocks(
        day, zone, hours.get(weekday, ()) if override.hours is None else override.hours
    )
    study_blocks = _wall_blocks(
        day, zone, study.get(weekday, ()) if override.study is None else override.study
    )
    fixed = _wall_blocks(
        day, zone, (*commitments.get(weekday, ()), *override.commitments)
    )
    available = _subtract(free, fixed)
    study_time = _merge(
        Block(max(a.start, b.start), min(a.end, b.end))
        for a in available
        for b in study_blocks
    )
    return Availability(_subtract(available, study_time), study_time, fixed)


def _task_order(task: PlanTask):
    return (
        task.deadline or date.max,
        -task.priority,
        -task.carry_over_count,
        task.created_at,
        task.id or 0,
    )


def _inside(slot: Block, allowed: Sequence[Block]) -> bool:
    return any(
        window.start <= slot.start < slot.end <= window.end for window in allowed
    )


def _overlaps(left: Block, right: Block) -> bool:
    return left.start < right.end and right.start < left.end


def check_plan(plan: DayPlan, *, gap_minutes: int = 5) -> None:
    all_slots: list[Block] = []
    work_slots: list[Block] = []
    gap = gap_minutes * MINUTE
    for task in plan.scheduled:
        allowed = (
            plan.availability.work if task.kind == "work" else plan.availability.study
        )
        slot = task.slot
        if (
            task.kind not in {"work", "study"}
            or slot is None
            or not _inside(slot, allowed)
        ):
            raise PlanError("Scheduled task lies outside its free time")
        if any(_overlaps(slot, fixed) for fixed in plan.availability.commitments):
            raise PlanError("Scheduled task overlaps a commitment")
        if any(_overlaps(slot, other) for other in all_slots):
            raise PlanError("Scheduled tasks overlap")
        if task.kind == "work":
            if any(
                _overlaps(slot, Block(other.start - gap, other.end + gap))
                for other in work_slots
            ):
                raise PlanError("Work tasks must be separated by the configured gap")
            work_slots.append(slot)
        all_slots.append(slot)
    if any(task.slot is not None for task in plan.unscheduled):
        raise PlanError("Unscheduled tasks cannot have times")


def build_day(
    today: date,
    timezone: str,
    availability: Availability,
    tasks: Iterable[PlanTask],
    queues: Iterable[SessionQueue] = (),
    *,
    gap_minutes: int = 5,
    carry: bool = True,
) -> DayPlan:
    if gap_minutes < 0:
        raise PlanError("Gap cannot be negative")
    scheduled: list[PlanTask] = []
    unscheduled: list[PlanTask] = []
    open_tasks: list[PlanTask] = []
    for task in tasks:
        if task.done:
            if task.day != today:
                continue
            (scheduled if task.slot else unscheduled).append(task)
        elif task.day == today or carry and (task.day is None or task.day < today):
            carried = task.day is not None and task.day < today
            open_tasks.append(
                replace(
                    task,
                    day=today,
                    slot=None,
                    carry_over_count=task.carry_over_count + int(carried),
                    preferred_start=None if carried else task.preferred_start,
                )
            )

    def place(task: PlanTask, *, not_before: datetime | None = None) -> bool:
        if task.minutes <= 0 or task.kind not in {"work", "study"}:
            raise PlanError("Task must have a positive duration and a valid kind")
        windows = availability.work if task.kind == "work" else availability.study
        gap = gap_minutes * MINUTE
        blocked = [
            Block(other.slot.start - gap, other.slot.end + gap)
            if task.kind == other.kind == "work"
            else other.slot
            for other in scheduled
            if other.slot is not None
        ]
        preferred = (
            wall_time_to_utc(today, task.preferred_start, ZoneInfo(timezone))
            if task.preferred_start is not None
            else None
        )
        for window in _subtract(windows, blocked):
            start = preferred or window.start
            if not_before is not None:
                start = max(start, not_before)
            slot = Block(start, start + task.minutes * MINUTE)
            if _inside(slot, (window,)):
                scheduled.append(replace(task, day=today, slot=slot))
                return True
        if preferred is not None:
            raise PlanError("Requested start time does not fit")
        return False

    for task in sorted(
        open_tasks,
        key=lambda task: (
            task.preferred_start is None,
            task.study_session_id is not None,
            _task_order(task),
        ),
    ):
        if not place(task):
            unscheduled.append(task)

    # A missed session must fit before its plan advances to any new sessions.
    missed = {task.study_session_id for task in unscheduled}
    latest: datetime | None = None

    def queue_order(queue: SessionQueue):
        close = (
            queue.interview
            and queue.deadline is not None
            and queue.deadline <= today + timedelta(days=7)
        )
        return (not close, queue.deadline or date.max, queue.plan_id)

    round_robin = deque(
        deque(queue.tasks)
        for queue in sorted(queues, key=queue_order)
        if queue.tasks
        and not any(task.study_session_id in missed for task in queue.tasks)
        and (not queue.interview or queue.deadline is None or today <= queue.deadline)
    )
    already = {task.study_session_id for task in scheduled}
    while round_robin:
        queue = round_robin.popleft()
        while queue and queue[0].study_session_id in already:
            queue.popleft()
        if not queue:
            continue
        next_task = queue.popleft()
        if place(next_task, not_before=latest):
            latest = scheduled[-1].slot.end
            if queue:
                round_robin.append(queue)
        else:
            unscheduled.append(replace(next_task, day=today, slot=None))

    plan = DayPlan(
        today,
        timezone,
        availability,
        tuple(sorted(scheduled, key=lambda task: task.slot.start)),
        tuple(unscheduled),
    )
    check_plan(plan, gap_minutes=gap_minutes)
    return plan
