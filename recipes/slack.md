# Tell a Slack channel about bugs that wait

**When:** people don't open the page by themselves. The channel gets one message after a hunt that asked something new, with
every bug that waits and a link. People still answer in the Inbox, where they see the whole issue. A hunt that asked nothing
posts nothing, and neither does one that failed. Tell them that silence doesn't mean "no bugs": the page says what went wrong.

**Ask the person:** which channel, and who is in it: they'll see bug titles, perhaps before a hole is fixed, and some may have
no access to the code. The address of the agent's page. Whether posting there is fine, with a clear yes before the first real
message. Say that the first message comes after the first hunt with a model, and that **Hunt now** and `run.py` post too.

## Steps

1. In `configuration/bug_hunter.py`, under the other constants:

   ```python
   # The Slack channel that hears about new bugs, by its ID (at the bottom of the channel's details in Slack).
   SLACK_CHANNEL = "C00000000"
   # Where people open this agent.
   PAGE = "http://127.0.0.1:8000"
   ```

2. Add `integrations/slack.py`:

   ```python
   """Tells a Slack channel which bugs wait for an answer."""

   from __future__ import annotations

   from datetime import timedelta
   from html import escape

   from cayu.connectors.slack import (
       MAX_SINGLE_MESSAGE_CHARACTERS,
       SlackClient,
       connections_from_environment,
       post_once,
   )
   from cayu.tasks import Task

   from configuration import bug_hunter
   from operations.approvals import Proposal


   def slack_client() -> SlackClient | None:
       connections = connections_from_environment()
       return None if connections is None else SlackClient(connections)


   def message(waiting: list[Proposal]) -> str:
       # A model wrote these after reading strangers' code. Escaped, they can't call the channel or hide a link.
       lines = [escape(f"• {bug.arguments['title']} ({bug.arguments['file']})", quote=False) for bug in waiting]
       return "\n".join([f"Bugs that wait for your answer: {bug_hunter.PAGE}", *lines])[:MAX_SINGLE_MESSAGE_CHARACTERS]


   async def tell(slack: SlackClient | None, waiting: list[Proposal], task: Task, failed_before: bool) -> str | None:
       """Post what waits, if this hunt asked something or the last message didn't arrive. Returns why it couldn't,
       which must not lose the hunt."""

       if not any(bug.hunt == task.id for bug in waiting) and not (failed_before and waiting):
           return None
       if slack is None:
           return "Slack isn't connected."
       try:
           # A hunt that starts again finds its message by the key, so it never posts twice. It looks no further
           # back than the hunt itself, with an hour for clocks that differ.
           since = task.created_at - timedelta(hours=1)
           await post_once(
               slack,
               bug_hunter.SLACK_CHANNEL,
               message(waiting),
               key=f"bug-hunter:{task.id}",
               since=since,
               unfurl_links=False,
           )
       except Exception as error:
           return f"Slack didn't take the message: {error}"
       return None
   ```

3. In `operations/workers.py`, import `slack_client` and `tell` from it, and `waiting_for_a_person` from
   `operations.approvals`. In `handle`, keep the last result, and tell the channel just before `complete_managed_task`:

   ```python
   previous = await last_result(app)
   report = await hunt.run(previous)
   ...
   failed_before = bool(previous and previous.get("slack_problem"))
   waiting = await waiting_for_a_person(app, source.repository)
   report["slack_problem"] = await tell(slack_client(), waiting, task, failed_before)
   ```

4. Show a failure on the page. In `web/src/agent/bugs.tsx`, add `slack_problem: z.string().nullish(),` to `hunt`, and
   next to the alert for `latest?.not_asked_again`:

   ```tsx
   {latest?.slack_problem ? <Alert variant="warning">Slack wasn't told about the last hunt: {latest.slack_problem}</Alert> : null}
   ```

   Then `npm --prefix web run build`, and commit `web/static`.

5. In `app.py`, after `app.register_provider(...)`, so that Cayu Cloud knows about it:

   ```python
   app.require_connection(
       "slack",
       connectors=("slack",),
       scopes=("chat:write", "channels:history"),
       description="Tells the team about bugs that wait for an answer.",
   )
   ```

6. Add `# SLACK_BOT_TOKEN=` to `.env.example`, and `"SLACK_BOT_TOKEN"` to the names `tests/conftest.py` removes.

## Test it without an account

`cayu.connectors.slack.testing.FakeSlack` answers like Slack, in memory. In `tests/test_slack.py`:

```python
import asyncio

from cayu.connectors.slack.testing import FakeSlack
from cayu.tasks import InMemoryTaskStore, TaskCreate

from configuration import bug_hunter
from integrations.slack import tell
from operations.approvals import Proposal


def bug(hunt, title="Totals are wrong <!channel>"):
    asked = {"title": title, "file": "shop/cart.py"}
    return Proposal("bug-1", "pending_approval", None, None, None, False, False, None, hunt, asked)


def told(slack, waiting, failed_before=False, times=1):
    async def exercise():
        task = await InMemoryTaskStore().create_task(TaskCreate(type="bug-hunt", task_id="this"))
        return [await tell(slack and slack.client(), waiting, task, failed_before) for _ in range(times)]

    return asyncio.run(exercise())


def channel():
    slack = FakeSlack()
    slack.add_channel("bugs", bug_hunter.SLACK_CHANNEL)
    return slack


def test_a_hunt_posts_once_with_all_that_waits_and_its_words_call_nobody():
    slack = channel()
    assert told(slack, [bug("this"), bug("earlier", "An old one")], times=2) == [None, None]
    [post] = slack.posts
    assert "Totals are wrong &lt;!channel&gt;" in post.text and "An old one" in post.text


def test_a_hunt_that_asked_nothing_posts_only_what_the_last_message_lost():
    slack = channel()
    assert told(slack, [bug("earlier")]) == [None] and not slack.requests
    assert told(slack, [bug("earlier")], failed_before=True) == [None] and len(slack.posts) == 1


def test_a_failure_is_told():
    assert "Slack didn't take the message" in told(FakeSlack(), [bug("this")])[0]  # It has no such channel.
    assert told(None, [bug("this")]) == ["Slack isn't connected."]
```

## With the real one

The Slack app needs the bot scopes `chat:write` and `channels:history` (`groups:history` for a private channel), and
has to be invited to the channel. The person puts the bot token in `.env` as `SLACK_BOT_TOKEN`. On Cayu Cloud an
administrator adds the connection and binds it to the `slack` slot: `uv run cayu cloud connections add --help` and
`uv run cayu cloud connections bind --help`.

Use a test channel first, and one hunt by hand, so that the first message in the real channel is no surprise: one message
arrives, and its link opens the page.

Email or another chat works the same way, with your own client in `tell`. If it can't look up what it sent, claim the
step first with `act_once` (`uv run cayu guide lost-worker`).
