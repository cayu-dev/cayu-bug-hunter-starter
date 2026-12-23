# Let some bugs through without asking

**When:** the team has approved dozens of reports, hardly declines any, and the asking has become the slow part. Not
before: until then every "no" teaches you what to write in `guidance.md`.

**What you give up:** nobody reads the issue before it is public to everyone who can see the repository. A wrong one
costs its reader's time, a run of wrong ones costs their trust. A report can also describe a hole before it is
fixed. And hunted code can contain text written to steer the model. So start with one folder where a wrong issue is
cheap, and only with bugs that a script showed here.

**Ask the person:** which folders, who looks at those issues instead, and what would make them turn it off again. This
needs their explicit yes.

## Steps

The program decides which bugs go through. The model never does, and isn't told.

1. In `configuration/bug_hunter.py`:

   ```python
   # Folders whose bugs are reported without asking, when a script showed them here. Everything else waits for a person.
   REPORT_WITHOUT_ASKING: tuple[str, ...] = ("tools/",)
   ```

2. In `tools/bug_issue.py`, add `"ask": {"type": "string", "enum": ["yes", "no"]}` to the properties and `"ask"` to
   `required`, and raise the tool's `behavior_version`.

3. In `operations/hunt.py`, add to `arguments` in `_propose`, with `from configuration import bug_hunter` at the top:

   ```python
   "ask": "no" if claim["proof"]["ran"] and claim["file"].startswith(bug_hunter.REPORT_WITHOUT_ASKING) else "yes",
   ```

   What failed is asked again with the arguments it had, and the folder may have been taken off the list since. So in
   `_ask_again`, decide it anew. Replace the call of `propose` with:

   ```python
   asked = proposal.arguments
   allowed = asked.get("ask") == "no" and asked["file"].startswith(bug_hunter.REPORT_WITHOUT_ASKING)
   await propose(self.app, asked | {"ask": "no" if allowed else "yes"}, self.run_id)
   ```

   What was once left to a person stays with a person. If you also followed `fix-pull-request.md`, "no" would open fixes that
   nobody read: say "yes" in both places when `files` isn't empty.

4. In `policies/tools.py`, let the tool run at once only when that says "no". Import `RequiredAllowlistRule` from
   `cayu.tools`, replace the rules in `build_tool_policy` with this, and raise its `behavior_version`:

   ```python
   {
       name: (RequiredAllowlistRule("ask", values=("no",)),) if name == "open_bug_issue" else (EveryCallRule(),)
       for name in external_tool_names
   },
   ```

5. In `domain/report.py`, the last sentence says that a person approved the issue. Take that out: the text is written before
   anyone knows.

6. In `README.md` and `guidance.md`, correct what they say about approval.

## Test it

A bug outside those folders still waits, which the tests you have show: add `"ask": "yes"` to the arguments in
`test_a_question_an_older_version_asked_can_still_be_read`. For the rest, set
`monkeypatch.setattr("configuration.bug_hunter.REPORT_WITHOUT_ASKING", ("api/",))` in a copy of
`test_a_bug_that_survives_waits_for_a_person_and_is_filed_once_approved`: the issue is there without an answer, and with
an empty `reproduction` it isn't.

Then that turning it off counts at once, also for what is tried again. Import `followed` from `operations/approvals.py` too:

```python
@pytest.mark.parametrize(("folders", "status", "filed"), [(("api/",), "completed", 1), ((), "pending_approval", 0)])
def test_what_is_tried_again_needs_the_permission_of_today(
    make_app, github, source, here, monkeypatch, folders, status, filed
):
    monkeypatch.setattr("configuration.bug_hunter.REPORT_WITHOUT_ASKING", ("api/",))
    bug = planted()
    app, _ = make_app([found(bug), verdict(claim=bug), NOTHING], github)
    github.fail("POST", f"/repos/{REPOSITORY}/issues", status=403)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "one", here).run(None)
            [claim] = report["claims"]
            assert (await latest(app, claim["bug"]))[0].status == "failed"
            monkeypatch.setattr("configuration.bug_hunter.REPORT_WITHOUT_ASKING", folders)
            await Hunt(app, source(), "two", here).run(report)
            return (await followed(app, claim["bug"], claim["session_id"]))[0].status  # As the page shows it.

    assert asyncio.run(exercise()) == status and len(github.repository(REPOSITORY).issues) == filed
```

With the real repository, look at every issue it opened in the first two weeks. To go back, make the tuple empty
and restart the worker.

## A new action that a person approves

Prefer one question: let `open_bug_issue` do more after the same yes, as `fix-pull-request.md` does. For something that
really needs an answer of its own, write a tool in `tools/`, list it in `proposal_tools` and `starter_external_tool_names` in
`agents/registration.py` and its arguments in `policies/review.py`, and ask with `app.propose_tool_call`. Decide first what
happens when it fails after the yes: only `operations/approvals.py` asks again, and only about bugs.
