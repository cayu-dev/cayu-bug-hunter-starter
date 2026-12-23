# Read code from somewhere other than GitHub

**When:** the code is on GitLab, Bitbucket or a server of your own.

**Ask the person:** the address, the project, and who can make a token that only reads code and issues. If bugs are filed
in another place than the code, see `another-tracker.md` too.

## What to replace

A hunt knows its code only through an object with these, and `GitHubSource` in `integrations/github.py` is the example:

| Member | What it gives |
| --- | --- |
| `repository`, `is_sample` | Its name, and `False`. |
| `await commit()` | The id of the newest commit. |
| `await tree(commit)` | A `Tree` (`domain/code.py`): each file's path and an id that changes when the file does. Links, submodules, files too large to read and unprintable names go in `left_out`, which the page shows. |
| `await code(tree)` | A `Code` with the contents of every file in the tree. |
| `await takes_issues()` | Why an issue couldn't be opened there, or `None`. |
| `await issues()` | Every issue, open or closed, as `{"id": "#12", "state", "title", "text"}`. |

If the host can't list everything in one answer, read on to the last page, and raise `NotReadable` when you can't. A part
that wasn't read must never look like a part without bugs.

## Steps

1. Write the class, in `integrations/gitlab.py` for example. For the calls, use Cayu's connection client, which keeps
   the token away from the model and the hunted code:

   ```python
   from cayu.connections import LocalConnections, LocalSlot

   connections = LocalConnections({"gitlab": LocalSlot("https://gitlab.example.com", {"PRIVATE-TOKEN": token})})
   answer = await connections.request("gitlab", "GET", "/api/v4/projects/42/repository/branches/main")
   branch = json.loads(answer.body)  # Look at answer.status first; answer.headers has the next page.
   ```

   Read the host's current documentation for the paths, the pages and the limits. Don't write them from memory.
   Where the host gives Git's own id for a file, check what you got with `blob_id`, as `_blob` does, and keep the cache.
2. In `operations/workers.py`, make your class where `GitHubSource` is made.
3. Change where a bug goes: `run` and `problem` in `tools/bug_issue.py`. Look for an issue that already has the bug's id
   (`args["bug"]`) before you open one, because an approval can be carried out twice after a crash. Keep the id in the
   issue's text, where a person doesn't trip over it.
4. In `domain/report.py`, change the link to a line of code. `plain_text` stops text from calling people on GitHub; check
   how your host reads `@name`, quick actions such as `/close` at the start of a line, and HTML, and make them harmless.
   The model wrote that text after reading strangers' code.
5. In `configuration/bug_hunter.py`, change what a repository's name looks like, and in `.env.example` the token's
   name. Add it to the names that `tests/conftest.py` removes and to `CREDENTIALS` in `tests/test_sandbox.py`.
6. Delete `integrations/github.py`, and turn the tests' `FakeGitHub` into a fake of your host.

## Test it without an account

`LocalConnections` takes a `transport`, so `httpx.MockTransport(answer)` can stand in for the host: `answer` gets each
`httpx.Request` and returns an `httpx.Response`. Copy the shape of real answers from the documentation. Test a second
page, a file that is too large, a refused token, and an approval that is carried out twice.

## With the real one

Read only at first: run one hunt, and compare the number of files in the tree with a checkout. Check `left_out`. Then,
with the person's yes, approve one bug in a test project and look at the issue it opened.

To run it on Cayu Cloud, see first whether Cloud can connect to it: `uv run cayu cloud connections --help`.
