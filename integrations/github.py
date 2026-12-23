"""Reads the repository to hunt in, and its issues, from GitHub.

This runs in the agent's own process, never in the sandbox. The GitHub credential stays in
Cayu's connector (or in Cayu Cloud, which adds it to each call), so neither the model nor the
hunted code can see it."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

from cayu.connections import MAX_BODY_BYTES
from cayu.connectors.github import GitHubClient, GitHubRateLimited, connections_from_environment
from cayu.connectors.github.client import RAW_MEDIA_TYPE

from domain.code import Code, Tree, blob_id


class NotReadable(RuntimeError):
    """The repository can't be read as it is. The message says what to do."""


def github_client() -> GitHubClient | None:
    """GitHub as this agent may use it, or None when it isn't connected."""

    connections = connections_from_environment(permissions={"contents": "read", "issues": "write"})
    return None if connections is None else GitHubClient(connections)


class GitHubSource:
    is_sample = False

    def __init__(self, repository: str, github: GitHubClient | None, cache: Path) -> None:
        if github is None:
            raise NotReadable("GitHub isn't connected. Set GITHUB_TOKEN, or connect GitHub in Cayu Cloud.")
        self.repository = repository
        self._read = github.with_permissions({"contents": "read"})
        self._issues = github.with_permissions({"issues": "read"})
        self._cache = cache
        self._path = f"/repos/{repository}"

    async def commit(self) -> str:
        """The newest commit of the default branch."""

        branch = (await self._read.get(self._path))["default_branch"]
        return (await self._read.get(f"{self._path}/branches/{quote(branch, safe='')}"))["commit"]["sha"]

    async def tree(self, commit: str) -> Tree:
        answer = await self._read.get(f"{self._path}/git/trees/{commit}", query={"recursive": "1"})
        if answer.get("truncated"):
            raise NotReadable(
                "The repository has more files than GitHub lists in one answer, so it can't be read whole."
            )
        blobs, left_out = {}, []
        for entry in answer["tree"]:
            if entry["type"] == "tree":
                continue
            path = entry["path"]
            # A link or a submodule isn't a file, and a larger file doesn't fit in one of Cayu's calls.
            regular = entry["type"] == "blob" and entry["mode"] != "120000" and entry.get("size", 0) <= MAX_BODY_BYTES
            # The sandbox takes no such names.
            plain = path == path.strip() and "\\" not in path and path.isprintable()
            if regular and plain:
                blobs[path] = entry["sha"]
            else:
                left_out.append(path)
        return Tree(self.repository, commit, blobs, tuple(left_out))

    async def code(self, tree: Tree) -> Code:
        """Every file, from the cache where it holds it. Files no longer in the tree leave the cache."""

        self._cache.mkdir(parents=True, exist_ok=True)
        wanted = sorted(set(tree.blobs.values()))
        try:
            # The client itself limits how many of these are under way at once. The first failure stops the rest.
            async with asyncio.TaskGroup() as group:
                reads = [group.create_task(self._blob(blob)) for blob in wanted]
        except ExceptionGroup as failed:
            # Anything else that went wrong isn't mended by waiting, so it is said first.
            others = [error for error in failed.exceptions if not isinstance(error, GitHubRateLimited)]
            if others:
                raise others[0] from None
            got = {
                blob
                for blob, read in zip(wanted, reads, strict=True)
                if not read.cancelled() and read.exception() is None
            }
            here = sum(blob in got for blob in tree.blobs.values())
            raise NotReadable(
                f"GitHub takes no more requests for now. {here} of {len(tree.blobs)} files are here, and the next hunt "
                "goes on with the rest."
            ) from failed.exceptions[0]
        contents = {blob: read.result() for blob, read in zip(wanted, reads, strict=True)}
        for old in self._cache.iterdir():
            if old.name not in contents:
                old.unlink(missing_ok=True)
        return Code(self.repository, tree.commit, {path: contents[blob] for path, blob in tree.blobs.items()})

    async def _blob(self, blob: str) -> bytes:
        kept = self._cache / blob
        if kept.is_file():
            data = kept.read_bytes()
            if blob_id(data, blob) == blob:
                return data
        data = (await self._read.request("GET", f"{self._path}/git/blobs/{blob}", accept=RAW_MEDIA_TYPE)).body
        if blob_id(data, blob) != blob:
            raise NotReadable(f"GitHub's answer for the file {blob} isn't that file.")
        unfinished = self._cache / f"{blob}.{os.getpid()}"
        unfinished.write_bytes(data)
        unfinished.replace(kept)
        return data

    async def takes_issues(self) -> str | None:
        """Why an approved issue couldn't be opened here, or None when it could."""

        about = await self._read.get(self._path)
        if about.get("archived"):
            return f"{self.repository} is archived, so it takes no issues."
        if about.get("has_issues") is False:
            return f"Issues are turned off in {self.repository}."
        return None

    async def issues(self) -> list[dict[str, Any]]:
        """Every issue, open or closed, as id, state, title and text."""

        # To the last page, however many: a duplicate can be the oldest one.
        page = await self._issues.list(f"{self._path}/issues", query={"state": "all"}, max_pages=sys.maxsize)
        return [
            {"id": f"#{i['number']}", "state": i["state"], "title": i["title"], "text": i.get("body") or ""}
            for i in page.items
            if "pull_request" not in i
        ]
