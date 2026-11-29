"""Opens an issue when Dependabot hasn't proposed a hyundai-kia-connect-api release.

Dependabot skips updates it can't resolve without saying so. For example, when the library
drops a Python version that requires-python still allows. So this checks PyPI for
releases newer than both uv.lock on main and every open Dependabot PR. If the oldest of
those has been out longer than GRACE, it opens an issue, or updates the one already open,
with uv's output from locking the latest release. Once Dependabot catches up, it closes
the issue.

Expects GH_TOKEN and GITHUB_REPOSITORY, and runs from the repository root.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

PACKAGE = "hyundai-kia-connect-api"
GRACE = timedelta(hours=48)
MARKER = "<!-- library-update-watch -->"
REPOSITORY = os.environ["GITHUB_REPOSITORY"]


def gh(*args: str, input: str | None = None) -> str:
    return subprocess.run(
        ["gh", "api", *args], input=input, capture_output=True, text=True, check=True
    ).stdout


def gh_json(*args: str):
    # --slurp wraps each page in an outer array, so flatten it.
    pages = json.loads(gh("--paginate", "--slurp", *args))
    return [item for page in pages for item in page]


def parse(version: str) -> tuple[int, ...] | None:
    """Final releases only: "5.4.4" -> (5, 4, 4); pre-releases and the like -> None."""
    if re.fullmatch(r"\d+(\.\d+)*", version):
        return tuple(int(part) for part in version.split("."))
    return None


def locked_version(lock: str) -> str:
    return next(p["version"] for p in tomllib.loads(lock)["package"] if p["name"] == PACKAGE)


def pypi_releases() -> dict[str, datetime]:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{PACKAGE}/json", timeout=30) as r:
        releases = json.load(r)["releases"]

    return {
        version: min(datetime.fromisoformat(f["upload_time_iso_8601"]) for f in files)
        for version, files in releases.items()
        if parse(version) and files and not all(f["yanked"] for f in files)
    }


def dependabot_versions() -> dict[int, str]:
    """The library version locked by each open Dependabot PR, by PR number."""
    versions = {}

    for pr in gh_json(f"repos/{REPOSITORY}/pulls?state=open&per_page=100"):
        if pr["user"]["login"] != "dependabot[bot]":
            continue

        lock = gh(
            "-H",
            "Accept: application/vnd.github.raw",
            f"repos/{REPOSITORY}/contents/uv.lock?ref={pr['head']['sha']}",
        )
        versions[pr["number"]] = locked_version(lock)

    return versions


def try_lock(version: str) -> str:
    """uv's output from locking `version`, as Dependabot would, in a scratch copy."""
    with tempfile.TemporaryDirectory() as scratch:
        for name in ("pyproject.toml", "uv.lock", ".python-version"):
            if Path(name).exists():
                shutil.copy(name, scratch)

        pyproject = Path(scratch, "pyproject.toml")
        pyproject.write_text(
            re.sub(rf'"{PACKAGE}==[^"]+"', f'"{PACKAGE}=={version}"', pyproject.read_text())
        )

        result = subprocess.run(
            ["uv", "lock", "--no-progress"],
            cwd=scratch,
            capture_output=True,
            text=True,
        )

    output = (result.stdout + result.stderr).strip()
    return output if result.returncode else f"uv locked {version} without errors.\n\n{output}"


def open_issue() -> dict | None:
    issues = gh_json(f"repos/{REPOSITORY}/issues?state=open&per_page=100")
    return next(
        (i for i in issues if "pull_request" not in i and MARKER in (i["body"] or "")), None
    )


def main() -> None:
    locked = locked_version(Path("uv.lock").read_text())
    proposed = dependabot_versions()
    releases = pypi_releases()

    newest_known = max([locked, *proposed.values()], key=parse)
    missing = sorted(
        (v for v in releases if parse(v) > parse(newest_known)), key=lambda v: releases[v]
    )
    issue = open_issue()

    print(f"Locked on main: {locked}. Open Dependabot PRs: {proposed or 'none'}.")

    if not missing:
        print(f"Nothing newer than {newest_known} on PyPI.")

        if issue:
            gh(
                f"repos/{REPOSITORY}/issues/{issue['number']}/comments",
                "-f",
                f"body=Dependabot has caught up: {newest_known} is now locked on main or "
                "proposed in an open PR. Closing.",
            )
            gh(
                "-X",
                "PATCH",
                f"repos/{REPOSITORY}/issues/{issue['number']}",
                "-f",
                "state=closed",
                "-f",
                "state_reason=completed",
            )
            print(f"Closed #{issue['number']}.")
        return

    waiting = datetime.now(UTC) - releases[missing[0]]
    age = str(waiting).split(".")[0]
    print(f"Not yet proposed: {', '.join(missing)}. Oldest released {age} ago.")

    if waiting < GRACE:
        print(f"Within the {GRACE} grace period, so leaving Dependabot to it.")
        return

    latest = missing[-1]
    prs = ", ".join(f"#{n} ({v})" for n, v in proposed.items()) or "none"
    release_lines = "\n".join(
        f"- [{v}](https://pypi.org/project/{PACKAGE}/{v}/), released "
        f"{releases[v]:%Y-%m-%d %H:%M} UTC"
        for v in missing
    )
    title = f"Dependabot hasn't proposed {PACKAGE} {latest}"
    body = f"""{MARKER}
Dependabot hasn't proposed these `{PACKAGE}` releases, the oldest of which came out more \
than {GRACE.total_seconds() / 3600:.0f} hours ago:

{release_lines}

`uv.lock` on main has **{locked}**. Open Dependabot PRs: {prs}.

Dependabot skips updates it can't resolve without saying so. Here's uv's output from \
locking {latest} the way Dependabot would:

<details><summary><code>uv lock</code> with <code>{PACKAGE}=={latest}</code></summary>

```
{try_lock(latest)}
```

</details>

The usual cause is the library raising its minimum Python above `requires-python`. In \
that case, bump the image's Python, `requires-python` and `.python-version` together. \
Dependabot's own logs are under Insights → Dependency graph → Dependabot.

This issue is updated daily, and closed automatically once Dependabot catches up. \
Workflow run: {os.environ.get("GITHUB_SERVER_URL", "https://github.com")}/{REPOSITORY}\
/actions/runs/{os.environ.get("GITHUB_RUN_ID", "")}
"""

    if issue:
        gh(
            "-X",
            "PATCH",
            f"repos/{REPOSITORY}/issues/{issue['number']}",
            "-f",
            f"title={title}",
            "-f",
            f"body={body}",
        )
        print(f"Updated #{issue['number']}.")
    else:
        created = json.loads(
            gh(f"repos/{REPOSITORY}/issues", "-f", f"title={title}", "-f", f"body={body}")
        )
        print(f"Opened #{created['number']}.")


if __name__ == "__main__":
    sys.exit(main())
