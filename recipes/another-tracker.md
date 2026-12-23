# File bugs in Linear, Jira or another tracker

**When:** the code is on GitHub, but nobody looks at GitHub issues.

**Ask the person:** which team, project and type a bug gets there, who looks at new ones, and who can make a key for it.
Also whether old bugs are there or in GitHub: the agent compares with them so that it doesn't report one twice.

## Steps

1. Add `integrations/tracker.py` with a small client. Cayu's connection client keeps the key away from the model:

   ```python
   from cayu.connections import LocalConnections, LocalSlot

   connections = LocalConnections({"tracker": LocalSlot("https://tracker.example.com", {"authorization": key})})
   answer = await connections.request(
       "tracker", "POST", "/api/issues",
       headers={"content-type": "application/json"}, body=json.dumps(issue).encode(),
   )
   made = json.loads(answer.body)  # Look at answer.status first.
   ```

   It needs three things: whether the key works, every known bug, and "open this once". Read the tracker's current
   documentation for them.
2. **Open it.** In `tools/bug_issue.py`, change `run` and `problem`. `run` first looks for an issue that carries
   `args["bug"]`, in a label, a field or the text, and returns that one: an approval can be carried out twice after a crash.
   That is what `ToolEffect.IDEMPOTENT` promises, so test it. Return `structured={"url": ..., "number": ...}` as now, since the
   page links to `url`. Raise `behavior_version`. Questions asked before the change are then asked again by themselves.
3. **Show it.** If the issue gets a team, a priority or an assignee, make each an argument of the tool: in its
   `input_schema`, in `arguments` in `_propose` (`operations/hunt.py`) and in `policies/review.py`. A person approves what
   they see. Give questions from before the change a value too, where `_ask_again` passes `proposal.arguments` to
   `propose`.
4. **Compare with it.** `issues()` in `integrations/github.py` gives the known bugs. Return the tracker's, or both, each as
   `{"id", "state", "title", "text"}` with an id that is the same every time. `names` in
   `_already_known` takes an id without a `#` for an earlier question, so change that if yours look like `ENG-12`. Read closed ones too, and all pages.
   `text` has to hold the bug's id (`args["bug"]`), so add it there if you keep it in a label or a field. By that the program
   knows its own issue. Without it, a bug whose approval was cut short counts as reported by someone else and is let go.
   When reading fails, let it raise: the hunt then asks nobody, instead of asking about a bug you have.
5. `takes_issues()` asks whether GitHub issues are turned on. Return `None`, or ask the tracker.
6. The report is Markdown, and `domain/report.py` writes it. If the tracker wants another format, change it there, and
   check that a title or a text can't call people with `@name`.
7. GitHub now needs only to be read: ask for `{"contents": "read"}` in `github_client()`, or with `"issues": "read"` if you
   compare with both. Change the README's advice on the token.

## Test it without an account

Give the tool a fake client, as `OpenBugIssue(github.client())` does in `tests/conftest.py`. Test that approving opens
one issue with exactly the text that was shown, that carrying it out twice opens one, that `issues()` gives it back with the
bug's id in `text`, and that nobody is asked while the tracker can't be read.

## With the real one

With the person's yes, use a test project. Approve one bug and look at how the text, the code and the links came out.
Then start another hunt in the same folder and check that the bug is recognised as known.

To run it on Cayu Cloud, see first whether Cloud can connect to it: `uv run cayu cloud connections --help`.
