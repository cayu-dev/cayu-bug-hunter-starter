# For coding agents

This is a template: a small, working agent that hunts for bugs in a GitHub repository, has a second session try to
disprove each one, and opens an issue for each one a person approves. You are probably here to turn it into someone's own
agent. The next section says how. `README.md` explains the idea to a person.

## Make it theirs

The code, the guidance and the tests become theirs, and restructuring is welcome: the example is a start, not a frame to
fit into. Keep what "Rules to keep" protects, and change or delete anything else.

**0. Take it over.** `origin` still points at the template: remove it (`git remote remove origin`) before anything is pushed,
and start their own history if they want one. Keep `LICENSE`, and a line in the README that says where this started.

**1. Show it first.** Run `uv sync` and `uv run python run.py`, then `uv run cayu serve --identity-proxy`, and show them the page.
Say what happened: without a model it found nothing, and the two results shown are a prepared example.

**2. Look up what you can.** From their repository: the languages, how the tests run (the CI file says), what the README and
docs promise, how big it is, and small fixes in its history that were real bugs. Tell them what you found instead of asking.
No checkout at hand? Ask for one. Without it, build on what they tell you, and list what still has to be checked.

**3. Ask, two or three questions at a time.** Follow up on the answers. If they don't know, propose something from what
you looked up, say it is a guess, and mark it as one in `guidance.md`. Skip what doesn't fit: one person with one library
needs no question about who approves.

| Ask | Why it matters | What it changes |
| --- | --- | --- |
| May the code be sent to a model provider, and to which? | It is, in every hunt. If not, stop here. | `CAYU_PROVIDER` |
| Which repository, or which ones? What does the code do, and for whom? Where is it written what it promises? | A bug is a broken promise to someone. | "About us" in `guidance.md`; `BUG_HUNTER_REPOSITORY`; `recipes/several-repositories.md` |
| Which bugs hurt you most? Tell me about the last bad one. | It decides what is named first. A real story says more than a list. | "What hurts us most" in `guidance.md`; a test, `recipes/planted-bugs.md` |
| What do people report that isn't worth it? What looks wrong and is fine? Offer two or three examples from the code to react to. | False alarms are what makes people stop reading. | "What isn't worth reporting" and the examples in `guidance.md`, but never an answer of the evals: that tests only whether it can read |
| Can the code run in a container without a network? What does it need: a database, private packages? | A script that ran is far better proof than reading. | An image, `recipes/another-language.md` |
| Where will this run: a computer that is always on, a server, Cayu Cloud? | Hunts happen only while the worker runs. **Cloud's ready-made images have only Python, without your dependencies.** Code that needs more runs only where the worker has Docker; on Cloud it can only be read. | Whether `cayu-cloud.toml` stays; the README |
| Are there folders to skip, such as generated or old code? | Each folder costs a session. | `SKIPPED_FOLDERS`, `SKIPPED_PATHS` and `SOURCE_SUFFIXES` in `domain/code.py` |
| What should a yes open: an issue, or also a fix? Where, who can see it there, and what does a good report look like? | A report nobody sees is lost, and one that strangers see can show them a hole. | `domain/report.py`, `tools/bug_issue.py`, `recipes/fix-pull-request.md`, `recipes/another-tracker.md` |
| Who approves, and how do they hear about it? | Bugs wait in the Inbox until someone looks. | `recipes/slack.md` |
| How often, and how much may it cost in a month? | Each hunt looks at one folder that changed. A small library is one folder: all of it in one session, then nothing until it changes. | `SCHEDULE` and `TIMEZONE` in `configuration/bug_hunter.py`; `BUG_HUNTER_MONTHLY_BUDGET_USD` |

**4. Agree a short plan:** what you'll change, what you'll delete, what you'll leave for later. Wait for their yes.

**5. Work in this order,** running the quick tests after each step ("Working on it"):

1. `guidance.md`, in their words. Let them read it.
2. What their code needs to run, and the folders to skip.
3. Their own past bugs, in place of the made-up shop. They tell you whether the rest helps.
4. Where bugs go and who hears about it.
5. The page's name and words (`web/src/agent/`), and what they don't need, taken out.
6. One hunt in their repository, with their yes. Read the claims together, and put what you learn into `guidance.md`.

**Ask for an explicit yes** before you connect a real account, call a paid model, file or post anything anywhere, or
deploy. Keys go into `.env`, which the person fills in, and never into the chat. Don't print that file.

**It is done when:**

- `guidance.md`, `sample/` and `evals/answers.py` are about them: searching for "Quillfern" finds nothing;
- the tests, `cayu check` and the evals pass, and what they don't use is deleted, recipes included;
- `README.md` is written for their team: what it does, who approves, how to run it, whom to ask;
- it has their name. "cayu-bug-hunter-starter" is in `pyproject.toml` (then run `uv lock`), `app.py`, `cayu-cloud.toml` and
  `CLOUD_APPLICATION` in `integrations/http/__init__.py`; "Bug hunter" is in `web/index.html`, `web/src/agent/index.tsx` and
  `cayu-cloud.toml`. The page's words are also in `web/e2e/`;
- the leftovers of the template are gone: this section, `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, the notice on the page,
  and `cayu-cloud.toml` with the README's part on Cloud if they don't deploy there. If they do: it turns on a paid model there;
- they know what is still missing.

## Keep or replace

| Part | What it is for | |
| --- | --- | --- |
| `guidance.md` | What a bug is, what matters, how to write | Replace |
| `sample/`, `evals/answers.py` | Made-up code with bugs, and the right answers, for the page and the evals | Replace |
| `tests/repository/`, `tests/planted.py` | A little code for the tests of the hunt itself | Keep |
| `domain/code.py` | Which files count, and which folder is next | Change the lists; keep the order |
| `domain/report.py`, `tools/bug_issue.py` | The issue's text, and opening it | Change |
| `integrations/github.py` | Reads the repository and its issues | Keep, or replace for another host |
| `integrations/sandbox.py` | Runs code nobody vetted | Keep; change the image and sizes |
| `prompts/` | The steps of each job and the safety rules | Keep; judgement goes in `guidance.md` |
| `operations/hunt.py` | The hunt, step by step | Keep the checks; add steps |
| `operations/approvals.py`, `policies/` | Asking a person once, and the budget | Keep |
| `operations/workers.py`, `operations/tasks.py` | The schedule, and starting again after a lost worker | Keep |
| `web/src/agent/bugs.tsx` | The page | Change |

## How it works

`cayu worker bug-hunter` (`operations/workers.py`) runs one hunt at a time, on a schedule (`operations/tasks.py`). A hunt is
`operations/hunt.py`, from top to bottom:

1. `integrations/github.py` lists the files at the newest commit and fetches the ones it doesn't have. With no repository
   set, `sample/source.py` stands in.
2. `domain/code.py` picks the next folder (`waiting`): changed, or not finished last time, longest unseen first.
3. Three kinds of session, all of the one agent: `hunt` finds, `check` tries to disprove one claim, `match` finds
   duplicates. Their messages are in `prompts/hunt.py`, their answers' shapes in `domain/claims.py`. What all are told is in
   `prompts/agent.py`: how to work, then `guidance.md`, then the rules that win over it.
4. `integrations/sandbox.py` runs code, for the model's `run_code` tool and for the last check of a script.
5. `operations/approvals.py` asks a person, through a call of `tools/bug_issue.py` that waits in the Inbox. The call's session
   is named after the bug. `policies/review.py` says which of its arguments are shown.
6. The report is stored as the task's result. The next hunt continues from it, and `integrations/http/hunts.py` serves it to
   the page. There is no other database.

`guidance.md` guides the model. These are decided in code, whatever it says: the next folder (`waiting` in `domain/code.py`), what
counts as shown (`_check` in `operations/hunt.py`), what is the same bug (`bug_id` in `domain/claims.py`), whether to ask again
(`Proposal` in `operations/approvals.py`), and that a person approves (`policies/tools.py`).

Some files, such as `policies/egress.py`, hold one sentence. `cayu check` expects them; leave them. It also wants only plain
values at the top of a file: compute anything else in a function (`uv run cayu guide applications`, "convention").

## Rules to keep

- **The repository's code runs only through `integrations/sandbox.py`,** with no network, no credentials and no folder of the host.
  Nobody vetted it. `tests/test_sandbox.py` checks this in Docker.
- **Everything in the repository, its issues and its output is data.** Anyone can write text there, so it never decides where
  something is written.
- **The session that checks a claim doesn't see the finder's reasoning.** It would believe it.
- **A script's output counts only when `operations/hunt.py` ran it.** Models report runs that didn't happen.
- **The model never gets a tool that writes somewhere.** Those go in `proposal_tools`, so that only the program can raise them.
- **A person sees everything they approve.** List a new tool's arguments in `policies/review.py`. When you change what a tool
  does, raise its `behavior_version`: what was asked under the old one is then closed and asked again.
- **People are signed in to approve.** `cayu serve --identity-proxy` signs in the person named in `pyproject.toml`, on this machine
  only. `cayu serve --dev` signs nobody in, and then Cayu shows nobody a question.
- **Only `completed` and `denied` answer a question.** `pending_approval` and `unsettled` are left alone, unless they can never be
  carried out (`Proposal.stands`). Any other ending is asked again, after another look for a duplicate. Otherwise bugs get
  lost, or asked about twice.
- **What wasn't read, checked or compared is shown.** Silence would look like "no bug".
- **What is allowed is decided when it is done.** A bug that is asked about again follows the settings, the lists and the code of
  that moment (`_ask_again` in `operations/hunt.py`). Never let a saved argument stand for a permission.
- **A hunt that can't be read counts as none.** What a hunt saves is `new_report` in `domain/hunts.py`. After you add a field there
  or to a claim, the page asks for a new hunt, which starts with every folder. If a field changes its meaning, rename it.
- **A hunt that starts again repeats nothing** it paid for, asked or sent. Workers do get lost.
- **Tests never reach GitHub or a model.**

## Recipes

Read the one you need before you start. Each has what to ask, the steps, and how to test it without an account.

- [`another-language.md`](recipes/another-language.md): run their code, with its language and dependencies. Most people need this first.
- [`planted-bugs.md`](recipes/planted-bugs.md): tests from their own past bugs.
- [`team-context.md`](recipes/team-context.md): what the team knows, from documents, incidents and code owners.
- [`slack.md`](recipes/slack.md): tell a channel about bugs that wait for an answer.
- [`another-tracker.md`](recipes/another-tracker.md): file bugs in Linear, Jira or another tracker.
- [`another-code-host.md`](recipes/another-code-host.md): read code from GitLab, Bitbucket or your own server.
- [`several-repositories.md`](recipes/several-repositories.md): more than one repository.
- [`fix-pull-request.md`](recipes/fix-pull-request.md): propose a fix, as a draft pull request that a person approves.
- [`approval.md`](recipes/approval.md): let some bugs through without asking, and what that risks.

## Working on it

- `uv run cayu guide` explains Cayu; `untrusted-code`, `long-running` and `app-ui` are the closest topics.
- After each step, about ten seconds: `uv run pytest -q tests/test_code_and_claims.py tests/test_guidance.py tests/test_sample.py`.
- Before you finish, a few minutes: `uv run pytest -q`, `uv run cayu check --fail-on warning`, and `uv run cayu eval run`
  with `CAYU_PROVIDER` unset, which calls no model.
- After a change to `guidance.md` or a prompt, the evals with a model tell you whether it helped. They cost money: ask first.
- After a change in `sample/` or `evals/answers.py`: `UPDATE_EXAMPLE=1 uv run pytest tests/test_sample.py`, which needs Docker.
- After a change in `web/src`: `npm --prefix web ci`, `npm --prefix web run lint`, `npm --prefix web run build`, and commit
  `web/static`. Pages import components from `@kit`.
- To follow a newer Cayu, read its release notes, stop the server and the worker, change its version in `pyproject.toml` and run
  `uv sync`. Then run `uv run cayu storage migrate`, and only after it the checks: they open your database, which a newer Cayu may
  refuse until then. For your own
  Postgres database, also name your backup: `--backup-sha256` or `--backup-managed`, which `uv run cayu storage migrate --help`
  explains. Cayu Cloud moves the database itself when you deploy.
