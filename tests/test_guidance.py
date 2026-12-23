"""guidance.md reaches the model in every session, can't be missing, and is deployed with the rest."""

import asyncio
import subprocess

import pytest

import configuration.bug_hunter as settings
from operations.hunt import Hunt
from prompts.agent import RULES
from planted import bug as planted
from sample.source import SampleSource

ROOT = settings.GUIDANCE.parent


@pytest.mark.usefixtures("project")
def test_every_session_reads_the_guidance_and_then_the_rules_that_win(make_app, here):
    bug = planted()
    verdict = {"verdict": "unsure", "reason": "I can't tell.", "path": [], "reproduction": ""}
    app, provider = make_app([{"claims": [bug], "read": "All."}, verdict])

    async def exercise():
        async with app:
            await Hunt(app, SampleSource(), "one", here).run(None)

    asyncio.run(exercise())
    assert len(provider.requests) == 2  # The hunt, and the second look.
    for request in provider.requests:
        text = "".join(
            part.text for message in request.messages if message.role == "system" for part in message.content
        )
        assert settings.guidance() in text
        assert text.index(settings.guidance()) < text.index(RULES)


@pytest.mark.parametrize("text", [None, "", " \n"])
def test_without_guidance_the_agent_doesnt_start(make_app, monkeypatch, tmp_path, text):
    path = tmp_path / "guidance.md"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(settings, "GUIDANCE", path)
    with pytest.raises(RuntimeError, match="guidance.md is missing or empty"):
        make_app([])


def test_guidance_is_among_the_files_a_deploy_uploads():
    """`cayu cloud deploy` uploads what Git knows or could add: everything .gitignore doesn't name."""

    ignored = subprocess.run(["git", "check-ignore", "--no-index", "-q", "guidance.md"], cwd=ROOT).returncode
    assert ignored != 0
