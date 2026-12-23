"""Choosing the next folder, and the checks on a claim that need no judgement."""

import pytest

from configuration import bug_hunter
from configuration.bug_hunter import sandbox_image
from domain.claims import BATCH, bug_id, exact_path, in_batches, mentions, problem_with, shown_by
from domain.code import Code, Tree, blob_id, folders, is_source, looked, waiting
from domain.report import fenced, issue_body
from planted import bug as planted, files


def tree(**blobs):
    return Tree("example/app", "c1", {path.replace("__", "/") + ".py": blob for path, blob in blobs.items()})


def test_each_folder_is_looked_at_once_until_it_changes():
    first = folders(tree(a__x="1", b__y="1"))
    seen = looked({}, first, "a", finished=True)
    assert waiting(first, seen) == ["b"]
    seen = looked(seen, first, "b", finished=True)
    assert waiting(first, seen) == []
    changed = folders(tree(a__x="1", b__y="2"))
    assert waiting(changed, seen) == ["b"]
    # A folder that is gone is forgotten.
    assert set(looked(seen, folders(tree(b__y="2")), "b", finished=True)) == {"b"}


def test_a_folder_that_keeps_changing_or_failing_never_holds_up_the_rest():
    seen, order = {}, []
    for turn in range(5):
        found = folders(tree(a__x=str(turn), b__y="0", c__z="0"))
        order.append(waiting(found, seen)[0])
        seen = looked(seen, found, order[-1], finished=order[-1] != "b")
    assert order == ["a", "b", "c", "a", "b"]


@pytest.mark.parametrize(
    ("path", "expected"),
    [(path, True) for path in ("app/cart.py", "main.go", "app/contest.py")]
    + [(path, False) for path in ("README.md", "tests/test_cart.py", "app/test_cart.py", "app/cart_test.go")]
    + [(path, False) for path in ("web/cart.test.ts", "web/types.d.ts", "node_modules/x/index.js")],
)
def test_only_the_projects_own_source_is_hunted_in(path, expected):
    assert is_source(path) is expected


def test_a_folder_can_be_skipped_by_its_path(monkeypatch):
    monkeypatch.setattr("domain.code.SKIPPED_PATHS", ("web/", "services/old/"))
    assert not is_source("web/cart.ts") and not is_source("services/old/pay.py")
    assert is_source("packages/web/cart.ts") and is_source("services/pay.py")


def test_blob_ids_are_gits():
    assert blob_id(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_a_claim_about_code_that_isnt_there_is_caught():
    code, claim = Code("example/app", "c1", files()), planted()
    assert "no text file" in problem_with(claim | {"file": "api/gone.py"}, code)
    assert "no line 900" in problem_with(claim | {"line": 900}, code)
    assert "nothing named pag" in problem_with(claim | {"function": "pag"}, code)
    assert "has no line `start = 0`" in exact_path([claim["path"][0] | {"code": "start = 0"}], code)[1]
    assert exact_path([], code)[1]
    # What isn't hunted in isn't reported either, however sure the model is.
    generated = "vendor/pages.py"
    with_more = Code("example/app", "c1", files() | {generated: files()["api/pages.py"]})
    assert "Nothing is reported about vendor/pages.py" in problem_with(claim | {"file": generated}, with_more)
    # A wrong line number is corrected to where the quoted code is.
    assert exact_path([claim["path"][0] | {"line": 1}], code)[0][0]["line"] == 9


def test_a_bug_keeps_its_name_when_its_words_and_line_change():
    claim = planted() | {"file": "stock/reservations.py", "function": "release_expired"}
    again = claim | {"title": "Other words", "line": 3, "function": "Reservations.release_expired()"}
    assert bug_id("Example/App", claim) == bug_id("example/app", again)
    assert bug_id("example/app", claim) != bug_id("example/other", claim)
    assert bug_id("example/app", claim) != bug_id("example/app", claim | {"function": "hold"})


def test_only_a_marked_line_shows_a_bug():
    assert shown_by("ready\n  BUG: 99 is not 100\n") == "BUG: 99 is not 100"
    assert shown_by("Traceback\nImportError: BUG: no") is None


def test_an_issue_is_compared_when_it_names_the_file_or_function():
    claim = planted()
    assert mentions(claim, "Crash in pages.py") and mentions(claim, "page() is wrong")
    assert not mentions(claim, "The homepage is slow")


def test_an_issue_mentions_nobody_and_its_code_cant_escape():
    claim = planted() | {"happens": "Ask @everyone. <!-- hidden -->", "reason": "@admin"}
    claim["proof"] = {"ran": True, "script": "echo '```'\necho @me", "output": "BUG: <!-- x -->", "path": claim["path"]}
    body = issue_body(claim, Code("example/app", "c" * 40, {}))
    assert "@everyone" not in body and "@admin" not in body and "<!--" not in body
    assert "````bash\necho '```'\necho @me\n````" in body  # The script stays exactly as it ran.
    assert "https://github.com/example/app/blob/" + "c" * 40 + "/api/pages.py#L9" in body
    assert fenced("plain") == "```\nplain\n```"


def test_a_long_list_of_known_bugs_is_split_and_nothing_is_lost():
    known = [{"id": f"#{n}", "text": "x" * 65_536} for n in range(7)] + [{"id": "#7", "text": "x" * (BATCH + 1)}]
    batches = in_batches(known)
    assert [item for batch in batches for item in batch] == known and [len(b) for b in batches] == [3, 3, 1, 1]
    assert in_batches([]) == []


def test_the_image_in_the_settings_file_is_used_and_the_variable_wins(monkeypatch):
    assert sandbox_image() == bug_hunter.SANDBOX_IMAGE
    monkeypatch.setattr(bug_hunter, "SANDBOX_IMAGE", "ours")
    assert sandbox_image() == "ours"
    monkeypatch.setenv("BUG_HUNTER_SANDBOX_IMAGE", "theirs")
    assert sandbox_image() == "theirs"
