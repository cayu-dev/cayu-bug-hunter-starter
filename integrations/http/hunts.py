"""THE AGENT'S OWN. The Bugs page's routes: the latest hunts, and hunting now."""

from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from cayu import CayuApp
from cayu.server.app_errors import AppErrorRoute
from cayu.server.etag import tagged_json
from cayu.server.operator_sign_in import may_change_dependency
from cayu.tasks import Task, TaskOrder, TaskQuery, TaskStatus, task_occurrence
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from configuration.bug_hunter import repository
from domain.hunts import has_no_source, is_readable
from operations.approvals import followed, waiting_for_a_person
from operations.tasks import HUNT, hunting_in, is_report, new_hunt, newest_hunt, was_hunt

# Hunts read at once. The page loads older ones when asked.
SHOWN = 20


class Start(BaseModel):
    after: str | None  # `last` as the page showed it.


def build_hunts_router(app: CayuApp, *, person: Any) -> APIRouter:
    router = APIRouter(route_class=AppErrorRoute)

    @router.get("/hunts")
    async def hunts(
        request: Request, response: Response, skip: int = Query(0, ge=0), signed_in: Any = Depends(person)
    ) -> Any:
        return tagged_json(request, response, await recent(app, skip))

    @router.post("/hunts/start", dependencies=[Depends(may_change_dependency(person))])
    async def hunt_now(start: Start | None = None) -> dict[str, str]:
        """Queue a hunt for the worker, unless one is already waiting or running. With `after`, also
        unless one has ended since, so asking again after a lost answer never pays for a second."""

        now = await _next(app)
        if now is not None:
            return {"task_id": now.id}
        ended = await _last(app)  # Read after, so a hunt that ends in between is noticed.
        if start is not None and start.after != (ended.id if ended else None):
            raise HTTPException(409, "A hunt ended after this page was loaded, so no new one was started.")
        # Named after the last hunt that ended, so two people who ask at once name the same one.
        named_after = f"{hunting_in()} {ended.id if ended else None}"
        while True:
            task_id = f"hunt-now-{sha256(named_after.encode()).hexdigest()[:32]}"
            try:
                await app.create_task(new_hunt(task_id=task_id))
            except ValueError:
                there = await app.task_store.load_task(task_id)
                if there is None:
                    raise
                if not was_hunt(there):
                    # It ended without a hunt, as another repository was set then. The next is named after it.
                    named_after = task_id
                    continue
            return {"task_id": task_id}

    return router


async def recent(app: CayuApp, skip: int = 0) -> dict[str, Any]:
    """One part of the hunts, newest first, and where the next part starts. One page of the store,
    however many hunts found nothing changed."""

    ended = await _last(app)  # Read before the hunts, so `last` is never newer than what is shown.
    now = await _next(app)
    # Every repository's, because `older` counts tasks of the store. `is_report` below picks this one's.
    query = TaskQuery(type=HUNT, status=TaskStatus.COMPLETED, order_by=TaskOrder.UPDATED_AT_DESC, offset=skip)
    tasks = await app.task_store.list_tasks(query)
    older = skip + len(tasks) if len(tasks) == query.limit else None
    last = await newest_hunt(app, TaskStatus.COMPLETED, is_report)
    # The last hunt is always shown, even when only skipped occurrences came since. Of the others,
    # those that found nothing changed are no news.
    shown = [last] if last and skip == 0 else []
    for position, task in enumerate(tasks, skip):
        if is_report(task) and task.result["folder"] is not None and task.id not in {one.id for one in shown}:
            if len(shown) == SHOWN:
                older = position
                break
            shown.append(task)
    failed = await newest_hunt(app, TaskStatus.FAILED)
    newest = await newest_hunt(app, TaskStatus.COMPLETED)
    problem = None
    if failed and (newest is None or failed.updated_at > newest.updated_at):
        error = failed.error or {}
        problem = f"The last hunt failed: {error.get('message') or error}"
    elif newest and not is_readable(newest.result or {}):
        problem = "The last hunt was saved by an earlier version of this agent, and this one can't read it. Hunt once more."
    let_go = last.result["let_go"] if last else {}
    return {
        "hunts": [await _hunt(app, task, let_go) for task in shown],
        "older": older,
        "hunting": now is not None,
        "sample": repository() is None,
        "waiting": len(await waiting_for_a_person(app, hunting_in())),
        "last": ended.id if ended else None,
        # A failed hunt never hides behind the last good one.
        "problem": problem,
    }


async def _hunt(app: CayuApp, task: Task, let_go: dict[str, str]) -> dict[str, Any]:
    report = {key: value for key, value in (task.result or {}).items() if key not in ("looked_at", "let_go", "lists")}
    report["claims"] = [{**claim, "answer": await _answer(app, claim, let_go)} for claim in report["claims"]]
    return {
        "id": task.id,
        "at": task.updated_at.isoformat(),
        "no_source": has_no_source(task.result or {}),
        "example": None,
        **report,
    }


async def _answer(app: CayuApp, claim: dict[str, Any], let_go: dict[str, str]) -> dict[str, Any] | None:
    """What a person has said about a proposed bug by now, not when the hunt ended."""

    if "session_id" not in claim:
        return None
    proposal, later = await followed(app, claim["bug"], claim["session_id"])
    if proposal is None:
        return None
    answer = {key: getattr(proposal, key) for key in ("status", "reason", "issue", "refusal")}
    if proposal.session_id in let_go:
        return answer | {"status": "let_go", "reason": let_go[proposal.session_id]}
    if later and not proposal.stands:
        return answer | {"status": "let_go", "reason": "A later hunt asked about this function instead."}
    if proposal.never_asked:
        return answer | {"status": "never_asked"}
    return answer | ({"status": "abandoned"} if proposal.abandoned else {})


async def _next(app: CayuApp) -> Task | None:
    """A hunt that runs, or that the worker can do now. One scheduled for later isn't."""

    series = await app.task_store.load_task_series(HUNT)
    paused = series is not None and series.paused

    def due(task: Task) -> bool:
        # An occurrence that comes due while the schedule is paused ends without a hunt.
        now = task.available_at is None or task.available_at <= datetime.now(UTC)
        return now and was_hunt(task) and not (paused and task_occurrence(task))

    # In the order a hunt goes through them, so one that moves on in between is still found.
    return (
        await newest_hunt(app, TaskStatus.PENDING, due)
        or await newest_hunt(app, TaskStatus.CLAIMED)
        or await newest_hunt(app, TaskStatus.RUNNING)
    )


async def _last(app: CayuApp) -> Task | None:
    """The last hunt that ended, however it did, even when it can't be read any more."""

    ended = [await newest_hunt(app, one) for one in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED)]
    return max((task for task in ended if task), key=lambda task: task.updated_at, default=None)
