"""Runs hunts: `cayu worker bug-hunter` on the schedule, and `uv run python run.py` one now."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from cayu import CayuApp
from cayu.runners import IsolatedBackendRegistry
from cayu.tasks import (
    Task,
    TaskStatus,
    complete_managed_task,
    run_task_worker,
    run_task_worker_until_idle,
    series_task_handler,
    worker_until_idle_requested,
)
from cayu.tasks.cloud_worker_exits import cloud_worker_id

from configuration.bug_hunter import blob_cache, repository
from integrations.github import GitHubSource, github_client
from operations.hunt import Hunt
from operations.tasks import ensure_schedule, is_for_here, last_result, new_hunt
from sample.source import SampleSource

EXAMPLE = Path(__file__).resolve().parents[1] / "sample" / "example.json"


def hunt_handler(sandboxes: IsolatedBackendRegistry | None = None) -> Callable[..., Any]:
    async def handle(app: CayuApp, task: Task, worker_id: str) -> None:
        if not is_for_here(task):
            await complete_managed_task(app.task_store, task, worker_id, {"other_repository": True})
            return
        name = repository()
        source = GitHubSource(name, github_client(), blob_cache()) if name else SampleSource()
        hunt = Hunt(app, source, task.id, sandboxes, restarts=task.restart_count)
        report = await hunt.run(await last_result(app))
        if report["sample"] and report["problem"]:
            report["example"] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        await complete_managed_task(app.task_store, task, worker_id, report)

    return handle


async def run_worker(app: CayuApp, stop: Any) -> Any:
    """`cayu worker bug-hunter`. On Cayu Cloud it returns when idle and is woken for the next hunt."""

    await ensure_schedule(app)
    handler = series_task_handler(app.task_store, hunt_handler())
    options = {
        # On Cayu Cloud it names the worker's run, by which Cloud tells that a run was lost.
        "worker_id": await cloud_worker_id(f"bug-hunter-{uuid4().hex[:12]}"),
        # A hunt whose worker died is started again, or the schedule would wait for it for good. As
        # soon as its lease is over, because only one worker runs (`worker_processes` in pyproject.toml).
        "reconcile_abandoned_after_s": 0,
        "restart_abandoned": True,
    }
    if worker_until_idle_requested():
        return await run_task_worker_until_idle(app, app.task_store, handler, **options)
    return await run_task_worker(app, app.task_store, handler, stop=stop, **options)


async def hunt_now(app: CayuApp) -> dict[str, Any]:
    """One hunt at once, in this process, recorded like a scheduled one. If one was already due,
    such as while no worker ran, it is that one: two would cost twice."""

    ran: list[str] = []
    hunt = hunt_handler()

    async def handle(app: CayuApp, task: Task, worker_id: str) -> None:
        if is_for_here(task):
            ran.append(task.id)
        await hunt(app, task, worker_id)

    async def work() -> None:
        handler = series_task_handler(app.task_store, handle)
        worker_id = f"hunt-now-{uuid4().hex[:12]}"
        await run_task_worker_until_idle(app, app.task_store, handler, worker_id=worker_id, max_tasks=1)

    await work()
    if not ran:
        task = await app.task_store.create_task(new_hunt())
        # Occurrences that end without a hunt, one after another, may be ahead of it in the queue.
        while not ran and (await app.task_store.load_task(task.id)).status is TaskStatus.PENDING:
            await work()
        if not ran:
            raise SystemExit("A worker that is already running took this hunt. Its result will be on the Bugs page.")
    done = await app.task_store.load_task(ran[0])
    if done.status is not TaskStatus.COMPLETED:
        raise SystemExit(f"The hunt ended {done.status.value}: {(done.error or {}).get('message') or done.error}")
    return done.result
