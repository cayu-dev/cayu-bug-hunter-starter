"""The made-up repository in `sample/repository/`, read like a real one but from disk."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from domain.code import Code, Tree, blob_id

ROOT = Path(__file__).resolve().parent / "repository"
NAME = "example/quillfern-shop"


def sample_code() -> Code:
    files = {
        path.relative_to(ROOT).as_posix(): path.read_bytes()
        for path in sorted(ROOT.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }
    commit = hashlib.sha1("".join(f"{path}\0{blob_id(data)}\n" for path, data in files.items()).encode()).hexdigest()
    return Code(NAME, commit, files)


class SampleSource:
    is_sample = True
    repository = NAME

    async def commit(self) -> str:
        return sample_code().commit

    async def tree(self, commit: str) -> Tree:
        return Tree(NAME, commit, {path: blob_id(data) for path, data in sample_code().files.items()})

    async def code(self, tree: Tree) -> Code:
        return sample_code()

    async def takes_issues(self) -> str | None:
        return "This code is made up, so there is nowhere to report it. In your repository you would be asked now."

    async def issues(self) -> list[dict[str, Any]]:
        return []
