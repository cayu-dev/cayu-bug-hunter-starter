"""The sample: what someone sees with no accounts, and the example shown when there is no model."""

import asyncio
import json
import os

from cayu.tasks import TaskStatus

from domain.code import folder_of, folders, looked
from domain.hunts import new_report
from evals.answers import bugs, decoys
from operations.hunt import Hunt
from operations.tasks import last_result
from operations.workers import EXAMPLE, hunt_now
from run import summary
from sample.source import SampleSource, sample_code

# The example that is shown without a model: a bug and a false alarm from evals/answers.py, and what a hunter would say
# about them. Change these when you change the sample.
BUG, FALSE_ALARM = bugs()["billing"], decoys()["billing"]
READ = "Both files in billing, the README and the tests."
IT_IS_REAL = "No caller hands out the remainder, and the README promises the shares add up."
IT_IS_NOT = "It rounds up on purpose: the function says an odd cent goes to the customer."
HOW = "Written by hand, then run through the same checks and sandbox as a real hunt. No model wrote it."


def _example(make_app, sandboxes):
    proof = {key: BUG[key] for key in ("path", "reproduction")}
    answers = [
        {"claims": [BUG, FALSE_ALARM], "read": READ},
        {"verdict": "real", "reason": IT_IS_REAL, **proof},
        {"verdict": "not_real", "reason": IT_IS_NOT, "path": [], "reproduction": ""},
    ]
    app, _ = make_app(answers)

    async def exercise():
        async with app:
            source = SampleSource()
            found, seen = folders(await source.tree(await source.commit())), {}
            for folder in found:  # The bug's folder is the only one left.
                seen = looked(seen, found, folder, finished=folder != folder_of(BUG["file"]))
            previous = {
                "repository": source.repository,
                "commit": "",
                "looked_at": seen,
                "waiting": [folder_of(BUG["file"])],
                "left_out": [],
                "let_go": {},
            }
            return await Hunt(app, source, "example", sandboxes).run(previous)

    report = asyncio.run(exercise())
    return {"how": HOW, **{key: report[key] for key in ("folder", "read", "claims")}}


def test_the_example_is_what_the_pipeline_makes_of_it(make_app, here):
    """After changing the sample or the checks: UPDATE_EXAMPLE=1 uv run pytest tests/test_sample.py"""

    if os.environ.get("UPDATE_EXAMPLE"):  # In the real sandbox, so Docker has to run.
        EXAMPLE.write_text(json.dumps(_example(make_app, None), indent=2) + "\n", encoding="utf-8")
    assert json.loads(EXAMPLE.read_text(encoding="utf-8")) == _example(make_app, here)


def test_without_a_model_the_example_is_shown_and_never_passed_off_as_a_result(make_app):
    app, _ = make_app([])

    async def exercise():
        async with app:
            report = await hunt_now(app)
            return report, await last_result(app)

    report, stored = asyncio.run(exercise())
    assert report == stored and report["claims"] == [] and report["problem"]
    assert report["example"]["how"] == HOW and report["folder"] in report["waiting"]
    assert "AN EXAMPLE, not a result of this hunt." in summary(report)


def test_a_repository_that_cant_be_read_fails_the_hunt_and_says_why(make_app, monkeypatch, tmp_path):
    monkeypatch.setenv("BUG_HUNTER_REPOSITORY", "example/shop")
    monkeypatch.chdir(tmp_path)
    app, provider = make_app([])

    async def exercise():
        async with app:
            try:
                await hunt_now(app)
            except SystemExit as error:
                return str(error), await last_result(app)

    said, stored = asyncio.run(exercise())
    assert "GitHub" in said and stored is None and not provider.requests
    assert TaskStatus.FAILED.value in said


def test_files_nobody_looked_at_are_named():
    report = new_report("example/app", "c" * 40, False)
    assert "Never looked at" not in summary(report)
    assert "Never looked at (links, submodules or too large to read): vendor/widgets" in summary(
        report | {"left_out": ["vendor/widgets"]}
    )


def test_compiled_files_are_no_part_of_the_sample(tmp_path, monkeypatch):
    """An image can hold them in every folder."""

    monkeypatch.setattr("sample.source.ROOT", tmp_path)
    (tmp_path / "shop" / "__pycache__").mkdir(parents=True)
    (tmp_path / "shop" / "cart.py").write_text("x = 1\n")
    (tmp_path / "shop" / "__pycache__" / "cart.cpython-314.pyc").write_bytes(b"\0\xff")
    assert list(sample_code().files) == ["shop/cart.py"]
