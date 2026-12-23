"""What you set for this agent: constants here, and what differs from one place it runs to another (accounts,
the sandbox image, the budget) from the environment, as .env.example lists it."""

from __future__ import annotations

import os
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from configuration.settings import configured_data_volume

# When a hunt runs, as a cron expression. Each hunt looks at one folder.
SCHEDULE = "0 6 * * *"
# The time zone of the schedule.
TIMEZONE = "UTC"
# What your code runs in: a Docker image, or a name from Cayu Cloud's sandbox catalog. None: plain Python.
SANDBOX_IMAGE: str | None = None
# How your team judges bugs. The model reads it in every session.
GUIDANCE = Path(__file__).resolve().parents[1] / "guidance.md"


def guidance() -> str:
    """The text of guidance.md. Without it the agent would judge by nothing you wrote, so it doesn't start."""

    text = GUIDANCE.read_text(encoding="utf-8").strip() if GUIDANCE.is_file() else ""
    if not text:
        raise RuntimeError(f"{GUIDANCE} is missing or empty. It tells the agent what counts as a bug for you.")
    return text


def _text(name: str) -> str | None:
    return os.environ.get(name, "").strip() or None


def repository() -> str | None:
    """The GitHub repository to hunt in, as owner/name. Unset: the made-up one in `sample/`."""

    name = _text("BUG_HUNTER_REPOSITORY")
    if name is not None and not re.fullmatch(r"[A-Za-z0-9-]+/[\w.-]+", name):
        raise ValueError("BUG_HUNTER_REPOSITORY must be owner/name, such as example/app.")
    return name


def monthly_budget() -> Decimal | None:
    """The most the agent may spend on model calls in a calendar month. Unset: no limit."""

    text = _text("BUG_HUNTER_MONTHLY_BUDGET_USD")
    if text is None:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        amount = Decimal(0)
    if not amount.is_finite() or amount <= 0:
        raise ValueError("BUG_HUNTER_MONTHLY_BUDGET_USD must be an amount in dollars, such as 100.")
    return amount


def sandbox_image() -> str | None:
    """BUG_HUNTER_SANDBOX_IMAGE, for a place that needs another image than the rest. Unset: the one above."""

    return _text("BUG_HUNTER_SANDBOX_IMAGE") or SANDBOX_IMAGE


def blob_cache() -> Path:
    """Files already fetched, by their Git id, so the next hunt fetches only what changed."""

    return data_folder() / "blobs"


def data_folder() -> Path:
    """What the project keeps between runs: Cayu Cloud's data volume, or `data/`."""

    return configured_data_volume() or Path(__file__).resolve().parents[1] / "data"
