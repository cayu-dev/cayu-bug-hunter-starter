# Run your code: dependencies, another language, a bigger sandbox

**When:** almost always, and first. The sandbox has plain Python and no network, so code that needs anything else can only
be read. Bugs are then shown by a path through the code, which is weaker proof than a script that ran.

**Cayu Cloud's ready-made images have only Python, without your dependencies.** Your own image works only where the worker has
Docker. So for other languages, or Python with dependencies, run the agent on a machine with Docker. Or let it hunt on Cloud
by reading only, and expect fewer and less certain bugs.

**Look up, don't ask:** the language and its version, the lock file, and how the tests are run (the CI file says). **Ask:**
which parts matter most, if it can't all run. Whether the tests need a database or another service: there is none in the
sandbox. Whether any dependency comes from a private registry.

## Make an image

It needs `bash`, `python3` (Cayu uses it to copy files in), your language, and your dependencies already installed.
Nothing of the repository's own code goes in: each run gets a fresh copy of that. Keep the Dockerfile in this project, as
`sandbox/Dockerfile`, and build it from the repository's folder:

```bash
docker build -t my-bug-hunter -f sandbox/Dockerfile path/to/the/repository
```

Then name it in `configuration/bug_hunter.py`: `SANDBOX_IMAGE = "my-bug-hunter"`. Build it again when the lock file changes.

Never leave a key, a registry's token or real data in the image: the hunted code can read all of it. For a private
registry, install in a first stage with `RUN --mount=type=secret` and copy only the packages into the last one.

**Python**, with a `requirements.txt`. For a package without dependencies, the first and the last line are enough:

```dockerfile
FROM python:3.13-slim
COPY requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt
RUN pip install --no-cache-dir pytest
```

`pip` runs the setup of a package that comes without a wheel, on a machine with a network. Read `requirements.txt` first. With
`--only-binary :all:` it refuses those packages instead.

**JavaScript or TypeScript**, one package, with npm:

```dockerfile
FROM node:24-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /deps
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
```

**A monorepo**, with pnpm workspaces. Every package has its own `node_modules`, so every manifest is needed:

```dockerfile
FROM node:24-slim AS packages
RUN npm install --global pnpm@10.18.0
WORKDIR /repository
COPY . .
# Only the manifests go on, in the folders that pnpm expects them in. None of the code.
RUN mkdir /deps && find . -name node_modules -prune -o \
    \( -name package.json -o -name pnpm-lock.yaml -o -name pnpm-workspace.yaml \) -print \
    | tar -cf - -T - | tar -xf - -C /deps
WORKDIR /deps
RUN pnpm install --frozen-lockfile --ignore-scripts

FROM node:24-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/* \
    && npm install --global pnpm@10.18.0
COPY --from=packages /deps /deps
# There is no network, so pnpm must not try to fetch another version of itself.
ENV npm_config_manage_package_manager_versions=false
```

Use the pnpm version that `package.json` names.

npm and pnpm run no install scripts here (`--ignore-scripts`), because those would run with a network, on the machine that builds. If a
package needs its script, read the script first and allow that one alone.

**Go.** It builds in `/tmp`, where it needs more room than there is: also follow "When it is too small", or every build ends with
"no space left on device".

```dockerfile
FROM golang:1.25
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /deps
COPY go.mod go.sum* ./
RUN go mod download
```

`go mod download` only fetches. It runs none of the packages.

**Java, with Maven and JUnit 5.** The build has a network, so nothing of the project may run in it: not its tests, and not its
build either, which can start any program. Only `pom.xml` goes in, and Maven only fetches what it names:

```dockerfile
FROM maven:3-eclipse-temurin-21 AS packages
# What Surefire fetches only when it runs tests. These are for Surefire 3.5.2 with JUnit 5.11.4: change them to yours.
RUN for artifact in \
      org.apache.maven.surefire:surefire-junit-platform:3.5.2 \
      org.junit.platform:junit-platform-commons:1.9.3 \
      org.junit.platform:junit-platform-launcher:1.11.4; \
    do mvn -q -Dmaven.repo.local=/m2 dependency:get -Dartifact=$artifact || exit 1; done
WORKDIR /project
COPY pom.xml ./
RUN mvn -q -Dmaven.repo.local=/m2 dependency:go-offline

FROM maven:3-eclipse-temurin-21
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
COPY --from=packages /m2 /m2
```

Read `pom.xml` and its parents first. Maven loads the build extensions and plugins that they name while it fetches, so a hostile one
could still run something. When a test in the sandbox stops because an artifact "has not been downloaded", add that artifact to the list.
A project with several modules needs each `pom.xml` in its place, which wasn't tried.

In the sandbox call it as `mvn -o -Dmaven.repo.local=/m2 -Daether.syncContext.named.factory=noop test`. `-o` keeps it off the
network, and the last option stops it from locking files in `/m2`, which it can't write to.

## Make the dependencies found

Python finds its packages by itself. Node looks for `node_modules` beside the code, and the code is copied to a new, empty
folder. So put them there before each script. In `configuration/bug_hunter.py`, for one package:

```python
# Runs before every script in the sandbox, in the copy of the repository, so that Node finds the packages.
SANDBOX_SETUP = "mkdir node_modules && ln -s /deps/node_modules/* /deps/node_modules/.[!.]* node_modules/"
```

It is a real folder that holds links, because the image can't be written to and tools such as Vitest write in `node_modules`.

For the monorepo, copy the packages' own `node_modules`. They hold relative links to your other packages, which must lead
to the copy of the code and not to the image. Name the folders that your packages are in:

```python
# Runs before every script in the sandbox, in the copy of the repository, so that Node finds the packages.
SANDBOX_SETUP = """\
if [ -d /deps ]; then
  (cd /deps && find packages services -name node_modules -prune -print0 | tar -cf - --null -T -) | tar -xf -
  mkdir -p node_modules && ln -s /deps/node_modules/* /deps/node_modules/.[!.]* node_modules/
fi"""
```

And in `integrations/sandbox.py`, with `from configuration.bug_hunter import SANDBOX_SETUP, sandbox_image`:

```python
command = ExecCommand.process("bash", "-c", f"{SANDBOX_SETUP}\n{script}")
```

One test in `tests/test_sandbox.py` lists the folder. Add `node_modules` to what it expects, and for a monorepo the folders
that hold it.

## Tell the agent

- In `guidance.md`, add a section "How to run our code": the commands for one test and for one file, and what can't
  run. The model writes better scripts when it doesn't have to find that out each time. For Node, say to call tools by
  `node_modules/.bin/NAME` and never with `npx`, which waits for a network that isn't there until the time is up.
- In `domain/code.py`, check that `SOURCE_SUFFIXES` has your language, and add generated code, migrations or old folders
  to `SKIPPED_FOLDERS`, or by their path to `SKIPPED_PATHS`. Nothing in them is hunted in or reported.

## When it is too small

Cayu's Docker sandbox has 512 MB of memory, one CPU, 128 processes, 256 MB for the files and 64 MB in `/tmp`. A script
gets 60 seconds, and the repository's files may come to 64 MB. Above a limit you see "couldn't run it", "ran out of
time" or a killed process.

- **Time and size of the files:** pass `limits=IsolatedLimits(timeout_s=300, max_input_bytes=200 * 1024 * 1024)`, from
  `cayu.runners`, to `run_isolated` in `integrations/sandbox.py`. Or copy less: leave pictures and data out of `files`.
- **Memory, processors and disk:** open the container yourself, with the same restrictions and larger numbers. In
  `integrations/sandbox.py`:

  ```python
  import secrets
  from collections.abc import AsyncIterator
  from contextlib import asynccontextmanager

  from cayu.runners import (
      DockerRunner,
      DockerTmpfsMount,
      DockerWorkloadRestrictions,
      IsolatedRunnerContext,
      Runner,
      default_isolated_backends,
  )

  GB = 1024**3
  LARGER = DockerWorkloadRestrictions(
      memory_bytes=4 * GB,
      memory_swap_bytes=4 * GB,
      cpu_quota_us=400_000,  # Four processors: 100,000 is one.
      pids_limit=1024,
      tmpfs=(
          DockerTmpfsMount(target="/tmp", size_bytes=GB, mode=0o1777, noexec=False),
          DockerTmpfsMount(target="/workspace", size_bytes=2 * GB, mode=0o750, noexec=False),
      ),
  )


  @asynccontextmanager
  async def larger_docker(context: IsolatedRunnerContext) -> AsyncIterator[Runner]:
      runner = await DockerRunner.create(
          f"bug-hunter-{secrets.token_hex(8)}",
          image=sandbox_image() or "python:3.13-slim",
          network="none",  # Never anything else: this runs code that nobody vetted.
          replace=False,
          workload_restrictions=LARGER,
          cancellation_cleanup="sandbox",
          timeout_cleanup="sandbox",
      )
      try:
          yield runner
      finally:
          await runner.close()


  def larger_backends() -> IsolatedBackendRegistry:
      registry = default_isolated_backends()
      registry.register("docker", larger_docker, replace=True)
      return registry
  ```

  and in `run_script`, pass `registry=registry or larger_backends()` to `open_isolated_runner`.

## Test it

In Docker, with no model and no account: `uv run pytest tests/test_sandbox.py` must still pass, because it shows that
the code gets no network and no keys. Then run a line of your own code in it:

```python
import asyncio

from integrations.sandbox import run_script

print(asyncio.run(run_script({"sum.ts": b"console.log(1 + 1 as number)"}, "node sum.ts")))
```

And one of the repository's own tests, with the files of a checkout. If that test passes, scripts can show bugs.

The evals' scripts also run on the machine that runs the tests, without the sandbox. Once `sample/` has code in another
language, CI needs that language: in `.github/workflows/ci.yml`, move `actions/setup-node` before the tests.
