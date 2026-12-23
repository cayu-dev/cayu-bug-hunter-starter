"""Composition-root contract tests."""

import asyncio
import tomllib
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path

from cayu.evals import ScriptedModelProvider
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore, TaskCreate, TaskQuery, TaskStatus

from app import build_app
from operations import workers
from operations.tasks import HUNT, hunt_task_type
from operations.workers import run_worker


def test_factory_returns_fresh_apps_and_preserves_injected_stores() -> None:
    sessions = InMemorySessionStore()
    tasks = InMemoryTaskStore()
    first = build_app(
        provider=ScriptedModelProvider([]),
        session_store=sessions,
        task_store=tasks,
    )
    second = build_app(
        provider=ScriptedModelProvider([]),
        session_store=InMemorySessionStore(),
        task_store=InMemoryTaskStore(),
    )

    assert first is not second
    assert first.session_store is sessions
    assert first.task_store is tasks
    assert first.knowledge_store is None


def test_the_worker_named_in_pyproject_exists() -> None:
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    module, name = project["tool"]["cayu"]["workers"]["bug-hunter"].split(":")
    assert getattr(import_module(module), name) is run_worker


def test_a_hunt_whose_worker_died_is_started_again(make_app, monkeypatch) -> None:
    late = timedelta()
    store = InMemoryTaskStore(ownership_clock=lambda: datetime.now(UTC) + late)
    app, _ = make_app([], task_store=store)
    monkeypatch.setattr(workers, "worker_until_idle_requested", lambda: True)

    async def exercise():
        nonlocal late
        async with app:
            await store.create_task(TaskCreate(task_id="hunt-now-first", type=HUNT, restartable=True))
            task = await store.claim_task("dead", TaskQuery(type=HUNT))
            await store.mark_claimed_task_execution_started(task.id, "dead", task.lease_expires_at)
            late = timedelta(minutes=10)
            ended = await run_worker(app, None)
            return await store.load_task(task.id), ended

    task, ended = asyncio.run(exercise())
    assert (task.status, task.restart_count) == (TaskStatus.COMPLETED, 1)
    assert ended.next_available_at is not None, "The schedule goes on."


def test_a_hunt_started_from_the_command_line_can_be_started_again() -> None:
    assert hunt_task_type("hunter").creation.restartable
