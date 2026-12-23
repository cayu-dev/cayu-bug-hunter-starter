# Hunt in several repositories

**When:** the bugs that matter are in more than one repository.

**Ask the person:** which ones, in what order of importance, and whether the same people answer for all of them. **Look
up:** whether they need different images to run (`another-language.md`).

## Two or three: run the agent once for each

The same project, deployed under another name with another `BUG_HUNTER_REPOSITORY`. Each has its own page, budget, image
and Inbox entries, and nothing in the code changes. `guidance.md` is shared, or keep a branch for each. Choose this when
the repositories have different people, different languages or different rules.

## More: take turns

One agent, one page, one budget. Each hunt that ends passes the turn to the next repository, also when it failed. Bugs are
already named after their repository, so their answers don't mix.

1. In `configuration/bug_hunter.py`, replace `repository()` with a list, `BUG_HUNTER_REPOSITORY=example/web,example/api`:

   ```python
   def repositories() -> tuple[str, ...]:
       """The GitHub repositories to hunt in, as owner/name, with commas between. Unset: the made-up one in `sample/`."""

       names = tuple(name.strip() for name in (_text("BUG_HUNTER_REPOSITORY") or "").split(",") if name.strip())
       for name in names:
           if not re.fullmatch(r"[A-Za-z0-9-]+/[\w.-]+", name):
               raise ValueError("BUG_HUNTER_REPOSITORY must be owner/name, such as example/app, with commas between.")
       return names
   ```

   `app.py` calls it where it called `repository()`.

2. In `operations/tasks.py`, `hunting_in` returns `",".join(repositories()) or SampleSource.repository`, and `is_for_here`
   ends with `return name in (None, hunting_in(), *repositories())`: a hunt that ended well names one of them, and any other
   names the whole list it was queued for. Each hunt continues from the last one in the same repository, and the first of
   these finds it. The second counts the turns:

   ```python
   async def last_in(app: CayuApp, repository: str) -> Task | None:
       """The last hunt to finish in one repository."""

       def there(task: Task) -> bool:
           return is_report(task) and task.result["repository"] == repository

       return await newest_hunt(app, TaskStatus.COMPLETED, there)


   async def hunts_ended(app: CayuApp) -> int:
       """How many hunts have ended, however they did and wherever they were: any number that grows takes turns."""

       count = 0
       for status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
           query = TaskQuery(type=HUNT, status=status, limit=1000)
           while tasks := await app.task_store.list_tasks(query):
               count += len(tasks)
               query = query.model_copy(update={"offset": query.offset + len(tasks)})
       return count
   ```

3. In `operations/workers.py`:

   ```python
   async def next_repository(app: CayuApp) -> str | None:
       """The one whose turn it is. A hunt that failed, or was lost, had its turn: one repository that can't be read
       never holds up the others."""

       names = repositories()
       return names[await hunts_ended(app) % len(names)] if names else None
   ```

   and in `handle`:

   ```python
   name = await next_repository(app)
   source = GitHubSource(name, github_client(), blob_cache() / name.replace("/", "__")) if name else SampleSource()
   ...
   last = await last_in(app, source.repository)
   try:
       report = await hunt.run(last.result if last else None)
   except Exception as error:
       # It still fails. The page finds the repository by this name.
       raise RuntimeError(f"{source.repository}: {error}") from error
   ```

   Each repository needs its own folder in the cache, because a hunt deletes the files there that its own repository
   doesn't have.

4. In `integrations/http/hunts.py`:
   - `"sample": not repositories()`, and `"waiting"` is the sum of `len(await waiting_for_a_person(app, name))` over
     `repositories() or (SampleSource.repository,)`;
   - the last hunt of each repository is always sent, and what a hunt let go is kept there. Replace the line that sets
     `shown` with the first two of these, and the one that sets `let_go` with the third:

     ```python
     reports = [one for name in repositories() or (SampleSource.repository,) if (one := await last_in(app, name))]
     shown = sorted(reports, key=lambda task: task.updated_at, reverse=True) if skip == 0 else []
     let_go = {session: why for one in reports for session, why in one.result["let_go"].items()}
     ```

   - a repository that can't be read stays named until a hunt in it succeeds, whatever the others did since. The same goes
     for one whose last hunt an earlier version saved. Below the lines that set `problem`:

     ```python
     # By the name in the message, not `is_for_here`: a failed hunt was queued for a list, which may have changed since.
     query = TaskQuery(type=HUNT, status=TaskStatus.FAILED, order_by=TaskOrder.UPDATED_AT_DESC)
     failures = await app.task_store.list_tasks(query)
     for name in repositories() or (SampleSource.repository,):

         def there(task: Task, name: str = name) -> bool:
             return was_hunt(task) and (task.result or {}).get("repository") == name

         good = await newest_hunt(app, TaskStatus.COMPLETED, there)
         bad = next((t for t in failures if (t.error or {}).get("message", "").startswith(f"{name}: ")), None)
         if bad and (good is None or bad.updated_at > good.updated_at):
             said = f"The last hunt failed: {bad.error['message']}"
         elif good and not is_report(good):
             said = f"The last hunt in {name} was saved by an earlier version of this agent, and this one can't read it."
         else:
             continue
         if said not in (problem or ""):
             problem = f"{problem or ''} {said}".strip()
     ```

5. In `web/src/agent/bugs.tsx`, name the repository of each hunt, since they alternate now: in `HuntSection`, `when` starts
   with `` `${item.repository}, ${new Date `` and so on. In `BugsPage`, below `latest`, find the last hunt of each:

   ```tsx
   const newest = (data?.hunts ?? []).filter((item, at, all) => all.findIndex((one) => one.repository === item.repository) === at);
   ```

   The header's `description` is then `` newest.map((item) => `${item.repository}: ${left(item)}`).join(" ") ``, and the two
   alerts for `latest?.not_asked_again` and `latest?.left_out` are made for each of `newest`, with its repository's name. Or
   what was left out in one repository would be hidden behind another. Build, and commit `web/static`.

6. Set `SCHEDULE` for the number of repositories: a hunt that finds nothing changed still uses up its turn, but no
   model. If one repository matters more, put it into `names` in `next_repository` twice.

## Test it without an account

`FakeGitHub` holds as many repositories as you add. With `BUG_HUNTER_REPOSITORY` set to two, three calls of `hunt_now`
take the first, the second and the first again, each continuing where it stopped:

```python
def test_repositories_take_turns_and_each_continues_where_it_stopped(make_app, monkeypatch, tmp_path):
    github = FakeGitHub()
    for name in ("example/web", "example/api"):
        github.add_repository(name)
        github.add_commit(name, "a" * 40, branch="main")
        for path, data in files().items():
            github.set_file(name, path, data, ref="main")
    monkeypatch.setenv("BUG_HUNTER_REPOSITORY", "example/web, example/api")
    monkeypatch.setattr("operations.workers.github_client", github.client)
    monkeypatch.setattr("operations.workers.blob_cache", lambda: tmp_path)
    app, _ = make_app([NOTHING] * 3, github)

    async def exercise():
        async with app:
            return [await hunt_now(app) for _ in range(3)]

    hunts = [(report["repository"], report["folder"]) for report in asyncio.run(exercise())]
    assert hunts == [("example/web", "api"), ("example/api", "api"), ("example/web", "billing")]
```

And one that the token can't read holds up nothing, and is named on the page:

```python
def test_a_repository_that_cant_be_read_has_its_turn_and_is_named(make_app, monkeypatch, tmp_path):
    github = FakeGitHub()
    github.add_repository("example/api")
    github.add_commit("example/api", "a" * 40, branch="main")
    for path, data in files().items():
        github.set_file("example/api", path, data, ref="main")
    monkeypatch.setenv("BUG_HUNTER_REPOSITORY", "example/web,example/api")
    monkeypatch.setattr("operations.workers.github_client", github.client)
    monkeypatch.setattr("operations.workers.blob_cache", lambda: tmp_path)
    app, _ = make_app([NOTHING] * 2, github)

    async def exercise():
        async with app:
            for _ in range(2):
                with pytest.raises(SystemExit):
                    await hunt_now(app)
                await hunt_now(app)
            return await recent(app)

    page = asyncio.run(exercise())
    assert [hunt["folder"] for hunt in page["hunts"]] == ["billing", "api"]
    assert page["problem"].startswith("The last hunt failed: example/web: ")
```

And one whose last hunt can't be read any more stays named too:

```python
def test_a_hunt_that_cant_be_read_any_more_isnt_hidden_by_another_repository(make_app, monkeypatch):
    monkeypatch.setenv("BUG_HUNTER_REPOSITORY", "example/web,example/api")
    app, _ = make_app([])

    async def exercise():
        web, api = new_report("example/web", "c1", False), new_report("example/api", "c1", False)
        del web["waiting"]  # As if it was saved before there was one.
        async with app:
            for report in (web, api):
                await app.task_store.create_task(new_hunt())
                task = await app.task_store.claim_task("worker", TaskQuery(type=HUNT))
                held = {"worker_id": "worker", "claim_generation": task.claim_generation}
                await app.task_store.complete_task(task.id, report, **held)
            return await recent(app)

    page = asyncio.run(exercise())
    assert [hunt["repository"] for hunt in page["hunts"]] == ["example/api"]
    assert page["problem"].startswith("The last hunt in example/web was saved by an earlier version")
```

## With the real ones

The token, or the connection on Cayu Cloud, has to reach every one of them (`--repository` can be repeated for
`cayu cloud connections bind`). The first round looks at every folder of every repository, so tell the person what the
first repository cost before you add the others.
