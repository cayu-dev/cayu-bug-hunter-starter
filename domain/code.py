"""A repository's files at one commit, and which folder to hunt in next. No I/O."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

SOURCE_SUFFIXES = frozenset(
    {
        ".c",
        ".cc",
        ".cjs",
        ".clj",
        ".cpp",
        ".cs",
        ".cts",
        ".dart",
        ".ex",
        ".exs",
        ".go",
        ".h",
        ".hpp",
        ".java",
        ".js",
        ".jsx",
        ".kt",
        ".lua",
        ".m",
        ".mjs",
        ".mts",
        ".php",
        ".pl",
        ".py",
        ".rb",
        ".rs",
        ".scala",
        ".sh",
        ".sql",
        ".svelte",
        ".swift",
        ".ts",
        ".tsx",
        ".vue",
    }
)
# Folders with nothing to hunt in, wherever they are: tests, other people's code and build output.
SKIPPED_FOLDERS = frozenset(
    {
        "__tests__",
        "build",
        "dist",
        "docs",
        "examples",
        "node_modules",
        "spec",
        "test",
        "tests",
        "testdata",
        "third_party",
        "vendor",
    }
)
# The same, by their path from the top of the repository, such as "web/" or "services/old/".
SKIPPED_PATHS: tuple[str, ...] = ()


@dataclass(frozen=True)
class Tree:
    """What is in the repository at a commit: each file's path and Git blob id."""

    repository: str
    commit: str
    blobs: dict[str, str]
    # Paths that can't be read or copied, such as links and submodules.
    left_out: tuple[str, ...] = ()


@dataclass(frozen=True)
class Code:
    """The files themselves. They were written by strangers: data here, and run only in a sandbox."""

    repository: str
    commit: str
    files: dict[str, bytes]

    def lines(self, path: str) -> list[str] | None:
        """A text file's lines, or None when there is no such file or it isn't text."""

        data = self.files.get(path)
        if data is None or b"\0" in data:
            return None
        return data.decode("utf-8", "replace").split("\n")


def blob_id(data: bytes, like: str = "") -> str:
    """Git's id for a file's contents, in the hash the repository uses (`like` is one of its ids)."""

    digest = hashlib.sha256 if len(like) == 64 else hashlib.sha1
    return digest(b"blob %d\0" % len(data) + data).hexdigest()


def folder_of(path: str) -> str:
    return str(PurePosixPath(path).parent)


def is_source(path: str) -> bool:
    if path.startswith(SKIPPED_PATHS):
        return False
    parsed = PurePosixPath(path)
    stem = parsed.name.removesuffix(parsed.suffix).lower()
    if parsed.suffix.lower() not in SOURCE_SUFFIXES or SKIPPED_FOLDERS & {p.lower() for p in parsed.parts[:-1]}:
        return False
    return not stem.startswith("test_") and not stem.endswith(("_test", ".test", ".spec", ".min", ".d"))


def lists_digest() -> str:
    """It changes when the lists above do, so that the next hunt looks again at which files count."""

    lists = (sorted(SOURCE_SUFFIXES), sorted(SKIPPED_FOLDERS), SKIPPED_PATHS)
    return hashlib.sha256(repr(lists).encode()).hexdigest()[:16]


def folders(tree: Tree) -> dict[str, str]:
    """Each folder with source files directly in it, and a digest that changes when they do."""

    files: dict[str, list[str]] = {}
    for path, blob in sorted(tree.blobs.items()):
        if is_source(path):
            files.setdefault(folder_of(path), []).append(f"{path}\0{blob}")
    return {folder: hashlib.sha256("\n".join(found).encode()).hexdigest()[:16] for folder, found in files.items()}


def waiting(found: dict[str, str], looked_at: dict[str, Any]) -> list[str]:
    """The folders to hunt in, next first: those that changed since they were last looked at, or
    whose last hunt didn't finish, the longest unseen first. So a busy folder, or one whose hunts
    keep failing, never holds up the rest."""

    def is_done(folder: str) -> bool:
        seen = looked_at.get(folder)
        return seen is not None and seen["finished"] and seen["digest"] == found[folder]

    def last_look(folder: str) -> tuple[int, str]:
        return looked_at.get(folder, {}).get("turn", 0), folder

    return sorted((folder for folder in found if not is_done(folder)), key=last_look)


def looked(looked_at: dict[str, Any], found: dict[str, str], folder: str, *, finished: bool) -> dict[str, Any]:
    """`looked_at` after a hunt in `folder`, without the folders that are gone."""

    turn = 1 + max((seen["turn"] for seen in looked_at.values()), default=0)
    kept = {name: seen for name, seen in looked_at.items() if name in found}
    return kept | {folder: {"digest": found[folder], "finished": finished, "turn": turn}}
