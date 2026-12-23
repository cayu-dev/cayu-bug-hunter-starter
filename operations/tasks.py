"""The hunt as a Cayu task: its schedule, and the last one's result."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from cayu import CayuApp
from cayu.tasks import (
    Task,
    TaskCreate,
    TaskCreationDefaults,
    TaskMisfirePolicy,
    TaskOrder,
    TaskQuery,
    TaskRecurrence,
    TaskSeries,
    TaskStatus,
    TaskTypeSpec,
)

from configuration import bug_hunter
from configuration.bug_hunter import repository
from domain.hunts import is_readable
from sample.source import SampleSource

HUNT = "bug-hunt"


def hunt_task_type(agent_name: str) -> TaskTypeSpec:
    """So `cayu task create bug-hunt --operation-id ID` starts a hunt on a running agent."""

    return TaskTypeSpec(
        name=HUNT,
        description="Hunt for bugs in the next folder that changed.",
        agent_name=agent_name,
        creation=TaskCreationDefaults(restartable=True),
        input_schema={"type": "object", "additionalProperties": False},
    )


def hunting_in() -> str:
    return repository() or SampleSource.repository


def new_hunt(**fields: Any) -> TaskCreate:
    """A hunt to queue. It names its repository, so that one queued on the made-up shop isn't the first real one."""

    return TaskCreate(type=HUNT, restartable=True, metadata={"repository": hunting_in()}, **fields)


def is_for_here(task: Task) -> bool:
    """Whether a hunt, queued or ended in any way, belongs to the repository that is set now. Every read of hunts goes
    through this. Its result says where it hunted, and without one, what it was queued for. One made with
    `cayu task create` that has no result names none, and counts."""

    name = (task.result or {}).get("repository") or task.metadata.get("repository")
    return name in (None, hunting_in())


def was_hunt(task: Task) -> bool:
    """One of this repository's. Not so for a task that ended without a hunt: its schedule was paused, or another
    repository was set when its turn came."""

    without = {"series_paused", "series_skipped", "other_repository"}
    return is_for_here(task) and not without & (task.result or {}).keys()


def is_report(task: Task) -> bool:
    """A hunt of this repository's that ended well and can still be read."""

    return was_hunt(task) and is_readable(task.result or {})


async def newest_hunt(app: CayuApp, status: TaskStatus, counts: Callable[[Task], bool] = was_hunt) -> Task | None:
    """The newest with this status that counts, however many others came since."""

    query = TaskQuery(type=HUNT, status=status, order_by=TaskOrder.UPDATED_AT_DESC)
    while tasks := await app.task_store.list_tasks(query):
        for task in tasks:
            if counts(task):
                return task
        query = query.model_copy(update={"offset": query.offset + len(tasks)})
    return None


async def last_result(app: CayuApp) -> dict[str, Any] | None:
    """What the last hunt to finish left for the next one."""

    task = await newest_hunt(app, TaskStatus.COMPLETED, is_report)
    return task.result if task else None


async def ensure_schedule(app: CayuApp) -> None:
    """Save the series of hunts, or move it when its schedule was changed."""

    state = await app.task_store.load_task_series(HUNT)
    start_at = state.series.recurrence.start_at if state else datetime.now(UTC)
    series = TaskSeries(
        series_id=HUNT,
        recurrence=TaskRecurrence(cron=bug_hunter.SCHEDULE, timezone=bug_hunter.TIMEZONE, start_at=start_at),
        task=new_hunt(),
        # Hunts missed while nothing ran become one late hunt.
        misfire_policy=TaskMisfirePolicy.FIRE_ONCE,
    )
    if state is None or state.series != series:
        await app.task_store.save_task_series(series, requeue=True)
