"""Works out the next release from the pull requests merged since the last one.

    release.py version [VERSION]   prints the version to release, or fails
    release.py draft               creates, updates or removes the draft of the next release
    release.py publish VERSION     publishes the release, using the draft if there is one

The version comes from the largest release:major/minor/patch label among those pull
requests. Anything on main that can't be accounted for is an error, not skipped, unless
VERSION says what to release. Needs the full git history, checked out at the commit to
release, and GH_TOKEN. See "Releasing" in the README.
"""

import json
import os
import re
import subprocess
import sys
import time
import tomllib

REPO = os.environ["GITHUB_REPOSITORY"]
LEVELS = {"release:none": 0, "release:patch": 1, "release:minor": 2, "release:major": 3}
RELEASE_WORKFLOW = f"https://github.com/{REPO}/actions/workflows/release.yml"
# The author of releases made with GITHUB_TOKEN.
BOT = "github-actions[bot]"


class Failure(Exception):
    pass


def intro(version: str) -> str:
    with open("uv.lock", "rb") as lock:
        packages = tomllib.load(lock)["package"]

    library = next(p["version"] for p in packages if p["name"] == "hyundai-kia-connect-api")

    return (
        f"Ships with hyundai-kia-connect-api {library}. "
        f"Docker: `mattlunn/kia-connect-bridge:{version}`"
    )


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def api(path: str, method: str = "GET", body: dict | None = None):
    command = ["gh", "api", f"repos/{REPO}/{path}", "--method", method]

    if body is not None:
        command += ["--input", "-"]

    result = subprocess.run(
        command, input=json.dumps(body) if body else None, capture_output=True, text=True
    )

    if result.returncode != 0:
        raise Failure(f"{method} {path} failed: {result.stderr.strip()}")

    return json.loads(result.stdout) if result.stdout else None


def parse(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise Failure(f"{version!r} isn't a version like 1.2.3")

    return tuple(int(part) for part in version.split("."))


def latest_version() -> str:
    tags = re.findall(r"^v(\d+\.\d+\.\d+)$", git("tag", "--list"), re.MULTILINE)

    if not tags:
        raise Failure("There are no version tags to count from")

    return max(tags, key=parse)


def pull_requests(sha: str) -> list[dict]:
    # GitHub can take a few seconds to link a new merge to its pull request.
    for delay in (0, 5, 10):
        time.sleep(delay)

        if merged := [
            pr
            for pr in api(f"commits/{sha}/pulls")
            if pr["merged_at"] and pr["base"]["ref"] == "main"
        ]:
            return merged

    return []


def next_version() -> str | None:
    """The version to release from HEAD, or None if nothing merged needs releasing."""
    latest = latest_version()
    level = 0
    problems = []
    seen = set()

    for sha in git("rev-list", "--first-parent", f"v{latest}..HEAD").split():
        found = pull_requests(sha)

        if not found:
            commit = git("log", "-1", "--format=%h (%s)", sha)
            problems.append(f"{commit} has no merged pull request")

        for pr in found:
            if pr["number"] in seen:
                continue

            seen.add(pr["number"])
            labels = [label["name"] for label in pr["labels"] if label["name"] in LEVELS]

            if len(labels) == 1:
                level = max(level, LEVELS[labels[0]])
            else:
                problems.append(f"#{pr['number']} needs exactly one release label")

    if problems:
        raise Failure(
            f"Can't tell what to release after v{latest}: {'; '.join(problems)}. "
            "Fix the labels, or run the Release workflow with a version."
        )

    major, minor, patch = parse(latest)

    return {
        0: None,
        1: f"{major}.{minor}.{patch + 1}",
        2: f"{major}.{minor + 1}.0",
        3: f"{major + 1}.0.0",
    }[level]


def version_to_release(requested: str) -> str:
    if requested:
        if parse(requested) <= parse(latest_version()):
            raise Failure(f"{requested} isn't newer than {latest_version()}")

        return requested

    if version := next_version():
        return version

    raise Failure(f"Nothing to release since v{latest_version()}")


def find_draft() -> dict | None:
    return next(
        (
            release
            for release in api("releases?per_page=100")
            if release["draft"] and release["author"]["login"] == BOT
        ),
        None,
    )


def save(version: str, draft: bool) -> None:
    sha = git("rev-parse", "HEAD")
    notes = api(
        "releases/generate-notes",
        "POST",
        {
            "tag_name": f"v{version}",
            "target_commitish": sha,
            "previous_tag_name": f"v{latest_version()}",
        },
    )["body"]
    body = f"{intro(version)}\n\n{notes}"

    if draft:
        # Publishing it by hand would tag a version that has no Docker image.
        body = f"> **Don't publish this here.** Run [Release]({RELEASE_WORKFLOW}).\n\n{body}"

    existing = find_draft()
    release = api(
        f"releases/{existing['id']}" if existing else "releases",
        "PATCH" if existing else "POST",
        {
            "tag_name": f"v{version}",
            "target_commitish": sha,
            "name": f"Next: v{version}" if draft else f"v{version}",
            "body": body,
            "draft": draft,
        },
    )
    print(f"{'Drafted' if draft else 'Published'} v{version}: {release['html_url']}")


def update_draft() -> None:
    if version := next_version():
        save(version, draft=True)
        return

    if draft := find_draft():
        api(f"releases/{draft['id']}", "DELETE")

    print(f"Nothing to release since v{latest_version()}")


def main(args: list[str]) -> int:
    try:
        match args:
            case ["version"]:
                print(version_to_release(""))
            case ["version", requested]:
                print(version_to_release(requested.strip()))
            case ["draft"]:
                update_draft()
            case ["publish", version]:
                save(version, draft=False)
            case _:
                raise Failure("Usage: release.py version [VERSION] | draft | publish VERSION")
    except Failure as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
