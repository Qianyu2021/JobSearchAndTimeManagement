"""Vercel entry point. Serverless copies are read-only Board snapshots with /tmp storage."""

import os

os.environ.setdefault("BOARD_MODE", "snapshot")
os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/jobpilot.db")
os.environ.setdefault("TWENTYFIFTH_STORE", "/tmp/25th/state.json")

from app.main import app  # noqa: E402,F401
