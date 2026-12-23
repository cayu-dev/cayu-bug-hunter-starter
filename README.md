# Bug hunter starter

A template for an agent that looks for real bugs in your code. One session finds them, a second one tries to prove
each wrong, and you decide which become issues. It works on made-up code as it is; you make it yours by changing it.
It is built on [Cayu](https://github.com/cayu-dev/cayu).

## Make it yours

Paste this into Claude Code or Codex, in the folder where you keep your projects:

```text
Help me build an agent that hunts for bugs in our code, starting from this template:
https://github.com/cayu-dev/cayu-bug-hunter-starter

1. Clone it into a new folder and read AGENTS.md.
2. Run it on its made-up data and show me what it does.
3. Ask me about us, a few questions at a time: what our code does and how it runs, which bugs hurt us most, what isn't worth reporting, and where a bug should be filed.
4. Agree a short plan with me. Then change the guidance, code, tests and evals to fit us, and take out what we don't need.
5. Show me the result, and tell me what is still missing.

Ask me before you connect a real account, spend money on a model or deploy anything. Never ask me to paste a key into this chat.
```

## See it work first

You need [uv](https://docs.astral.sh/uv/) and nothing else. It hunts in a small made-up shop that has bugs planted in
it. Without a model it can't find any, so it shows a prepared example, marked as one.

<!-- new-user-test: setup -->
```bash
uv sync
uv run python run.py
```

Then open <http://127.0.0.1:8000/>:

<!-- new-user-test: serve http://127.0.0.1:8000/ -->
```bash
uv run cayu serve --identity-proxy
```

It signs you in, on this machine only, so that you can approve. To hunt from the page and every day, also run
`uv run cayu worker bug-hunter` in another terminal.

## How it works, and why

1. **One folder at a time, and only if it changed.** A small task gets a careful look, and a quiet day costs nothing.
2. **One session looks for bugs.** It reads, searches and runs the code, and judges by [`guidance.md`](guidance.md),
   where your team says what a real bug is.
3. **A new session tries to prove each one wrong.** It sees the claim, not the reasoning, because a model that has
   convinced itself is a poor judge of its own work. This is what keeps false alarms down.
4. **The program runs the proof again.** A model can say that a script failed. Only what the script prints here
   counts. If the code can't run, each line on the path to the bug must be in the code as quoted.
5. **What you already know is left out:** your issues, open or closed, and what you were asked before.
6. **You decide.** You see the exact issue in the Inbox, and approving opens it. Decline with a reason: later hunts read it.

The page also shows what was disproved and what couldn't be read, so that silence never passes for "no bugs".

## What you'll change, and what to keep

You'll probably change `guidance.md`, the image your code runs in, where bugs are filed and who hears about them. There
are instructions in [`recipes/`](recipes) for Slack, other code hosts and trackers, other languages, several
repositories, fixes as pull requests, and tests from your own past bugs. Keep the second session, the check of the proof,
the sandbox and the approval. [`AGENTS.md`](AGENTS.md) says why, and how it all fits together.

## Connect your own accounts

Copy `.env.example` to `.env`, fill in what you need, and add `--env-file .env` after `uv run` in the commands above. Give the
page and the worker the same file: a question asked under other settings can't be approved, and the next hunt asks again.

1. **A model.** `CAYU_PROVIDER` and that provider's key. Try it on the made-up shop first.
2. **Docker**, running. Your code runs in a container, never on your machine itself.
3. **Your repository.** `BUG_HUNTER_REPOSITORY`, and a `GITHUB_TOKEN` for that repository alone that can read its contents
   and write its issues. The first hunt asks GitHub once for each different file, and a personal token gets
   [5,000 requests an hour](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api). In a larger
   repository that hunt stops and says so. What it got is kept, and the next hunt goes on with the rest.
4. **What your code needs to run.** The sandbox has plain Python and no network. For anything else, build an image
   ([how](recipes/another-language.md)).

## What it costs

You pay for the model: one session to look, one for each bug claimed, and one to compare with known issues. With
`BUG_HUNTER_MONTHLY_BUDGET_USD` set, for example to `100`, it stops calling the model once a month's calls have cost that much.

## What it can and can't do

- It never changes your code. It opens an issue only after a person approves that exact issue.
- Your code runs with no network, no keys and none of your files. The model provider does receive the code it reads.
- It knows a bug by its file and function, so a second bug in a function you already answered about isn't raised.
- It can still be wrong. Two sessions that agree, and a script that prints what they expected, are not proof.

## Put it on Cayu Cloud

<!-- new-user-test: skip needs a Cayu Cloud account -->
```bash
uv run cayu cloud login
uv run cayu cloud deploy .
```

It needs no model key there. Set the repository with
`uv run cayu cloud env set BUG_HUNTER_REPOSITORY=example/app --application cayu-bug-hunter-starter`, and bind a GitHub
connection to its `github` slot (`uv run cayu cloud connections bind --help`), so it never holds a token. Your own sandbox
image doesn't work there. Cloud has only Python, without your dependencies: anything else is read, not run.

## Check it

<!-- new-user-test: check -->
```bash
uv run pytest -q
uv run cayu check --fail-on warning
uv run cayu eval run
```

The evals score two things: finding the planted bugs, and leaving alone what only looks wrong. They test your model when
`CAYU_PROVIDER` is set. Without it they only show that the evals work.

Licensed under [Apache 2.0](LICENSE). Changes are in [`CHANGELOG.md`](CHANGELOG.md).
