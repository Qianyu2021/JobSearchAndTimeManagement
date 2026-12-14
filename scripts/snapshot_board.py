"""Export the tracked Vercel Board threads and attachments for a read-only deployment.

Run locally with an authenticated Board CLI:  python scripts/snapshot_board.py
"""

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from app.services import twenty_fifth as hour  # noqa: E402

out = hour.SNAPSHOT_DIR
board = hour.load_state()["board"]
(out / "artifacts").mkdir(parents=True, exist_ok=True)
for task_id in board.values():
    data = hour.read_task(task_id, max_age=0)
    text = json.dumps(data, indent=1)
    # Public deployment: drop the person's Board handle and account ID; keep agent names.
    text = re.sub(r"vercel:user:[A-Za-z0-9]+", "vercel:user:redacted", text)
    for handle in {m.group(1) for m in re.finditer(r'"handle": "([^"/]+)', text)}:
        text = text.replace(handle, "team-member")
    (out / f"{task_id}.json").write_text(text)
    for reply in data.get("replies", []):
        for att in reply.get("attachments", []):
            target = out / "artifacts" / att["id"] / Path(att["name"]).name
            target.parent.mkdir(parents=True, exist_ok=True)
            cached = hour.STORE.parent / "artifacts" / att["id"] / Path(att["name"]).name
            if cached.exists():
                target.write_bytes(cached.read_bytes())
                continue
            for attempt in range(3):
                try:
                    hour._board("download", att["id"], str(target))
                    break
                except hour.BoardError:
                    if attempt == 2:
                        raise
taken = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
(out / "index.json").write_text(json.dumps({"taken_at": taken, "board": board}, indent=1))
print(f"Snapshot of {len(board)} Board task(s) written to {out} at {taken}")
