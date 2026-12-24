# Changes

Each version says what changed and how to bring it into a copy you have already made.

## 0.1.2

- The template uses Cayu 0.33.0. Its own code hasn't changed.
- When you approve something, the whole text now stands in its place. A long one was split into pieces before.

### In your copy

1. Move to Cayu 0.33.0 as `AGENTS.md` says under "To follow a newer Cayu". What waits for your approval then still waits, and can be approved as before. If you had
   an approval open meanwhile, open it again before you decide.

## 0.1.1

- **Correct fixes were refused for RSpec, for Go and for Node's own test runner** (`recipes/fix-pull-request.md`), because the program
  didn't recognise a failed assertion there. It does now. In Go, which has no assertions, a test counts only if what it prints compares
  what it got with what it wanted.
- **A test whose error said nothing passed for a proof** (the same recipe): one that began with an empty line, or was only a name such as
  `ValueError`. It no longer does.
- **Vitest with an ES-module config didn't start in the sandbox** (`recipes/another-language.md`). `node_modules` was a link to a
  folder that nobody can write to. It is now a folder with links in it.
- **A repository without a file that counts as source looked as if nothing had changed.** The page and `run.py` now say that no source
  files were found. A change to the lists in `domain/code.py` now counts at the next hunt, not only after the next commit.
- **The first hunt in a repository with thousands of files ended with GitHub's bare refusal,** once an hour's requests were used up. It
  now stops asking and says how many files it has. The next hunt goes on with the rest, and the README says so.
- `recipes/fix-pull-request.md`: when an earlier try had left a branch without a pull request, a new fix for the same bug was
  refused. It now goes on that branch, if only the token's own account wrote there. The recipe also says how to get one report from
  Maven, and what Node, Go and RSpec need.
- `recipes/another-language.md` has images for Go, which needs the larger sandbox, and for Java with Maven. It also says what each
  build can run while it has a network.
- `recipes/another-tracker.md`: a bug's id has to be in the text that `issues()` returns, or the agent can take its own issue for
  someone else's.

### In your copy

Stop the server and the worker first. If you haven't changed a file, take it over whole.

1. `integrations/github.py`: `code` in `GitHubSource`, and `GitHubRateLimited` in the import from `cayu.connectors.github`.
2. `domain/code.py`: `lists_digest`. `domain/hunts.py`: `has_no_source`.
3. `operations/hunt.py`: in `run`, the lines from `report["lists"]` to the `if same_code` that they serve, in place of the old `if`.
   Import `lists_digest` from `domain.code`.
4. `integrations/http/hunts.py`: `_hunt`. `run.py`: `summary`. Both import `has_no_source` from `domain.hunts`. Hunts you have
   saved can still be read.
5. `web/src/agent/bugs.tsx`: `no_source` in `hunt`, the section "No source files found" in `HuntSection`, `left`, and the line
   about hunts that are left out. Build, and commit `web/static`. In `web/e2e/bugs.spec.ts`, a hunt needs `no_source: false`.
6. If your code runs with Node, change `SANDBOX_SETUP` in `configuration/bug_hunter.py` as the recipe says now.
7. If you propose fixes, take over all of `domain/fix.py` but your own `is_test`, and `leftover="reset"` in `tools/bug_issue.py`. **Raise
   the tool's `behavior_version`,** or a question from before would approve what it didn't say. Those questions are then closed and asked
   again. Their fixes aren't tested again, so look at the test before you say yes. If you had changed `ASSERTION`, start your own
   pattern with `\A`, because it is now looked for in the whole text. Then run one test that fails on an assertion and one that fails
   on something else.
8. If you file bugs in another tracker, check that `issues()` returns the bug's id in `text`.

## 0.1.0

The first version.
