# Test it on bugs you really had

**When:** as soon as the guidance is yours. Only your own past bugs show that it finds yours, and that a change to
`guidance.md` made it better and not worse.

**Look up, don't ask:** fixed bugs. Search the closed issues and the history (`git log --oneline -i --grep=fix`) for
small fixes with a clear cause. **Ask:** which three or four of these hurt? Which reports looked right and turned out
not to be bugs? Those are worth as much: they show when it cries wolf.

**No past bugs at hand,** or no checkout? Make up three small ones of the kinds they fear, and say in `evals/answers.py`
that they are made up. Replace them when a real one turns up.

## Steps

The made-up shop in `sample/repository/` is what the evals hunt in and what the page shows without a model. Replace it.
The tests of the hunt itself use code of their own (`tests/repository/`), so they don't notice.

1. Give each past bug a folder in `sample/repository/`, named after what the code does and not after the bug, with one bug
   at most in a folder. Take the code from just before the fix (`git show COMMIT^:path/to/file`). Keep the function, what
   calls it, and the comment or document that says what it should do. Cut the rest, rename what is private, and take out
   every hint, such as a comment that was added with the fix. It must still run in the sandbox.
2. Do the same for each false alarm. The tests need at least one of each. It may share a folder with a bug, but not the function.
3. Write the right answers in `evals/answers.py`, by folder: `bugs()` and `decoys()`, in the form that is there. `line` and
   `code` are copied exactly. The script prints a line that starts with `BUG:` only while the bug is there.
4. Delete the shop's folders, its answers and its `sample/repository/README.md`. Change `NAME` in `sample/source.py`, and keep it
   an `owner/name`.
5. In `tests/test_sample.py`, choose the bug and the false alarm that the page shows, and what is said about them (`BUG` to
   `IT_IS_NOT`). Then run `UPDATE_EXAMPLE=1 uv run pytest tests/test_sample.py`, which needs Docker.

`uv run pytest tests/test_evals.py` checks that every answer is about the code as it is, that every script shows its bug, and
that the evals fail a model that misses it. It runs the scripts on this machine, so what they need (Node, for example)
has to be here too.

## Use it

Without a model, `uv run cayu eval run` only shows that the evals work. With `CAYU_PROVIDER` set it asks your model, one
session for each folder, bug and false alarm, which costs money: ask first. Run it before and after a change to `guidance.md`
or the model, a few times, because answers vary. When it misses one, look at what it read before you change the guidance:
often it couldn't run the code (`another-language.md`).

Don't put the answers in `guidance.md`, as an example either. The evals would then test only whether it can read.

Add a case whenever someone declines a report, or finds a bug that the agent had looked at and missed.
