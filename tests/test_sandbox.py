"""The sandbox itself, in Docker: the repository's code gets no network, no credentials and no files
of this machine. Skipped where Docker isn't running."""

import asyncio
import subprocess

import pytest

from integrations.sandbox import run_script
from planted import files


def _docker() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _docker(), reason="Docker isn't running here.")

CREDENTIALS = ("GITHUB_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")
PROBE = r"""
echo "names: $(compgen -e | tr '\n' ' ')"
echo "files: $(ls -A | tr '\n' ' ')"
echo "user: $(id -u)"
echo "interfaces: $(ls /sys/class/net | tr '\n' ' ')"
python3 - <<'PY'
import os, socket

targets = {"address": ("1.1.1.1", 443), "metadata": ("169.254.169.254", 80), "host": ("172.17.0.1", 22)}
for name, target in targets.items():
    try:
        socket.create_connection(target, timeout=5).close()
        print(f"{name}: REACHED")
    except OSError as error:
        print(f"{name}: blocked, {error}")
try:
    print("lookup: REACHED", socket.gethostbyname("example.com"))
except OSError as error:
    print("lookup: blocked,", error)
print("docker socket:", os.path.exists("/var/run/docker.sock"))
PY
"""


def test_the_code_reaches_no_network_and_finds_no_credentials(monkeypatch):
    # This process has them, as the running agent does.
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "not-a-real-one")
    done = asyncio.run(run_script(files(), PROBE))
    assert done.problem is None and done.exit_code == 0, done
    print(done.output)
    said = dict(line.split(": ", 1) for line in done.output.splitlines() if ": " in line)
    assert "REACHED" not in done.output
    assert all(said[probe].startswith("blocked") for probe in ("address", "metadata", "host", "lookup")), said
    # Only the loopback interface can be up; some kernels also list tunnels that lead nowhere.
    assert "eth0" not in said["interfaces"].split()
    assert not set(CREDENTIALS) & set(said["names"].split())
    assert said["docker socket"] == "False"
    assert "billing" in said["files"].split() and ".git" not in said["files"].split()


def test_one_run_leaves_nothing_for_the_next():
    asyncio.run(run_script({"a.txt": b"one"}, "echo changed > a.txt; echo x > left.txt"))
    done = asyncio.run(run_script({"a.txt": b"one"}, "cat a.txt; echo; ls"))
    assert done.output.split() == ["one", "a.txt"]


def test_output_that_was_cut_short_proves_nothing():
    done = asyncio.run(run_script({}, "head -c 20000000 /dev/zero | tr '\\0' 'x'"))
    assert done.exit_code == 0 and done.cut and not done.finished
