from datetime import date

import pytest

from app.services import twenty_fifth as hour

DAY = date(2026, 12, 14)


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(hour, "STORE", tmp_path / "25th.json")
    monkeypatch.setattr(hour, "SEEDED_LINKS", {})
    calls = []

    def fake_board(*args, timeout=30):
        calls.append(args)
        if args[:2] == ("tasks", "create"):
            return f"msg_{'0' * 8}-0000-0000-0000-{len(calls):012d}_1\n"
        raise hour.BoardError("offline")

    monkeypatch.setattr(hour, "_board", fake_board)
    hour._cache.clear()
    return calls


def test_classification_keeps_learning_and_approval_human():
    lanes = {t.key: hour.classify(t.title) for t in hour.DEMO_TASKS}
    assert lanes == {
        "search": "agent", "resume": "hybrid", "setup": "agent",
        "flashcards": "agent", "star": "agent", "sysdesign": "agent", "companies": "agent",
        "practice": "human", "mock": "human", "rehearsal": "human", "review": "human",
    }
    assert hour.classify("Attend interview with Acme") == "human"
    assert hour.classify("Something unknown") == "human"
    assert hour.classify("Build a system design plan") == "agent"
    assert hour.classify("Sign off the offer letter") == "human"


def test_before_plan_overdraws_and_after_plan_carries_honestly():
    m = hour.mission(DAY, refresh_board=False)
    assert (m["metrics"]["total"], m["metrics"]["delegated"], m["metrics"]["human"]) == (570, 420, 150)
    assert m["metrics"]["overdraft"] == 450
    assert m["before"]["unscheduled"]
    assert [s["key"] for s in m["after"]["scheduled"]] == ["practice", "review", "rehearsal"]
    assert [s["key"] for s in m["after"]["unscheduled"]] == ["mock"]
    assert m["after"]["scheduled"][0]["start"] == "18:00"
    assert m["after"]["scheduled"][-1]["end"] <= "20:00"


def test_plot_twist_replans_honestly():
    hour.plot_twist(True)
    m = hour.mission(DAY, refresh_board=False)
    assert m["available"] == 90
    assert [s["key"] for s in m["after"]["unscheduled"]] == ["mock", "rehearsal"]
    assert m["after"]["scheduled"][0]["start"] == "18:30"


def test_approve_creates_board_tasks_once(store):
    first = hour.approve()
    assert sorted(first["created"]) == ["companies", "flashcards", "resume", "search", "setup", "star", "sysdesign"]
    second = hour.approve()
    assert second["created"] == []
    creates = [c for c in store if c[:2] == ("tasks", "create")]
    assert len(creates) == 7
    assert all("--as" in c and "planner" in c and "--idempotency-key" in c for c in creates)


def test_unreachable_board_is_never_shown_as_done():
    hour.approve()
    m = hour.mission(DAY)
    assert m["metrics"]["verified_count"] == 0
    assert all(lane["status"]["label"] == "Board unreachable" for lane in m["lanes"])


def test_lane_status_requires_inspector_for_verified(monkeypatch):
    thread = {
        "message": {"text": "brief", "createdAt": "t0", "author": {"name": "planner"},
                    "task": {"state": "completed", "result": "ok"}},
        "replies": [{"text": "Factory Droid session 91fe31d7-2357-400c-9a46-6e290fe0cfc6 done. Factory reported 19.1 s",
                     "createdAt": "t1", "author": {"name": "night-shift"}, "attachments": []}],
    }
    monkeypatch.setattr(hour, "read_task", lambda tid, max_age=8: thread)
    tid = "msg_73cfa092-821f-4734-9c89-cf231ee38c98_1"
    assert hour.lane_status(tid)["label"] == "Completed (unverified)"
    thread["replies"].append({"text": "13/13 pass", "createdAt": "t2", "author": {"name": "inspector"}, "attachments": []})
    status = hour.lane_status(tid)
    assert status["verified"] and status["factory_seconds"] == 19.1


def test_attachment_must_belong_to_tracked_task():
    with pytest.raises(hour.BoardError):
        hour.download_attachment("../../etc/passwd", [])
    with pytest.raises(hour.BoardError):
        hour.download_attachment("att_00000000-0000-0000-0000-000000000000", [])
