"""What a person sees before they approve: the exact issue, not only the tool's name."""

import os
import secrets

from cayu.approvals import HumanReviewPolicy, ToolArgumentReview

from configuration.bug_hunter import data_folder
from configuration.settings import configured_public_authority_alias_codec
from tools.bug_issue import OpenBugIssue


def build_review_policy() -> HumanReviewPolicy:
    """Cayu Cloud gives the key that ties an approval to what was shown. Elsewhere the project
    keeps one of its own in `data/`, which the web page and the worker share."""

    shown = {OpenBugIssue.spec.name: ("repository", "title", "body")}
    if configured_public_authority_alias_codec() is not None:
        return ToolArgumentReview(shown)
    return ToolArgumentReview(shown, binding_key=_local_key())


def _local_key() -> bytes:
    path = data_folder() / "review.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        # Written whole under another name first: the page and the worker may start together.
        mine = path.with_name(f"review.key.{os.getpid()}")
        mine.write_bytes(secrets.token_bytes(32))
        mine.chmod(0o600)
        try:
            os.link(mine, path)
        except FileExistsError:
            pass
        mine.unlink()
    return path.read_bytes()
