"""Runs the hunted repository's code, which nobody here has vetted, where it can do no harm.

Each script gets a new sandbox with a fresh copy of the files and nothing else: no network, no
credentials, no files of this machine. Cayu picks a Docker container locally and one of Cayu
Cloud's sandboxes when deployed (`cayu guide untrusted-code`)."""

from __future__ import annotations

from dataclasses import dataclass

from cayu.runners import (
    CloudIsolatedOptions,
    DockerIsolatedOptions,
    IsolatedBackendRegistry,
    open_isolated_runner,
    run_isolated,
)
from cayu.runners.base import ExecCommand

from configuration.bug_hunter import sandbox_image


@dataclass(frozen=True)
class ScriptRun:
    exit_code: int | None = None
    output: str = ""
    # Why nothing ran, such as no Docker on this machine.
    problem: str | None = None
    # Its output was longer than what was kept.
    cut: bool = False

    @property
    def finished(self) -> bool:
        """It ran to its end and all it printed is here, so what it didn't print means something."""

        return self.exit_code == 0 and not self.cut


async def run_script(
    files: dict[str, bytes], script: str, registry: IsolatedBackendRegistry | None = None
) -> ScriptRun:
    image = sandbox_image()
    options = {"docker": DockerIsolatedOptions(image), "cayu-cloud": CloudIsolatedOptions(image)} if image else None
    try:
        async with open_isolated_runner(options=options, registry=registry) as runner:
            # Not ExecCommand.bash, which runs `sh` in Docker.
            command = ExecCommand.process("bash", "-c", script)
            run = await run_isolated(runner, command, inputs=files, outputs=())
    except Exception as error:  # Docker, Cloud's broker and the copy each fail in their own way.
        return ScriptRun(problem=f"The sandbox couldn't run it ({type(error).__name__}): {error}")
    result = run.result
    output = "\n".join(text.rstrip() for text in (result.stdout, result.stderr) if text.strip())
    cut = result.stdout_truncated or result.stderr_truncated
    if cut:
        output += "\n(The output was longer; the rest was cut.)"
    if result.timed_out:
        output += "\n(It was stopped: it ran out of time.)"
    return ScriptRun(exit_code=None if result.timed_out else result.exit_code, output=output, cut=cut)
