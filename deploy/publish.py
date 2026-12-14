"""Rebuilds the website on a server and puts the new copy on show, if anything has changed.

Usage, inside the builder container (see compose.yaml):
    python deploy/publish.py [--force]

Settings come from the environment:
    SITE_ROOT      Folder the web server reads. Default /srv/mate.
    SITE_COMMIT    Commit of this repository being built. Set by update.sh.
    BUILD_FLAGS    Options passed to scripts/build_site.py, such as "--local-media --preview".
    NOTIFY_URL     Optional. Fetched after every run that ends well; "/fail" is added to it
                   after a run that does not. Any service that takes such pings will do.

Layout under SITE_ROOT:
    releases/<UTC time>/   One built copy of the site per publish.
    current                Link to the release on show. The web server serves this.
    state/published.json   What the release on show was built from, and when.

A run compares the commit of this repository and the newest commit of every model repository in
_registry.yml with those in state/published.json. If none differ and the release on show is less
than MAX_AGE_HOURS old, nothing is built. Otherwise the site is built into a new release. The
link is moved to it only if the build exits with 0, which it does only when its own checks pass;
a failed build is deleted and the release on show stays. --force builds whatever the comparison
says.

Exit status: 0 if the site on show is up to date after the run, 1 if a build or a lookup failed.
"""
import argparse
import datetime
import json
import os
import shlex
import shutil
import subprocess
import sys
import urllib.request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts import ingest_models  # noqa: E402  (needs REPO_ROOT on the path)

SITE_ROOT = os.environ.get("SITE_ROOT", "/srv/mate")
RELEASES_DIR = os.path.join(SITE_ROOT, "releases")
CURRENT_LINK = os.path.join(SITE_ROOT, "current")
STATE_PATH = os.path.join(SITE_ROOT, "state", "published.json")
BUILD_SCRIPT = os.path.join(REPO_ROOT, "scripts", "build_site.py")

MAX_AGE_HOURS = 24
"""A release older than this is rebuilt even if no repository changed, so that what the build
looks up elsewhere (whether a DOI resolves) is refreshed."""
KEEP_RELEASES = 3
LOOKUP_TIMEOUT = 60
NOTIFY_TIMEOUT = 20
TIME_FORMAT = "%Y%m%dT%H%M%SZ"


def newest_commit(repo: str, branch: str) -> str:
    """Looks up the newest commit of a branch of a GitHub repository.

    Args:
        repo: The repository, as "owner/name".
        branch: The branch.

    Returns:
        The commit id.

    Raises:
        RuntimeError: If the repository cannot be reached or has no such branch.
    """
    url = f"https://github.com/{repo}.git"
    try:
        result = subprocess.run(["git", "ls-remote", url, f"refs/heads/{branch}"],
                                capture_output=True, text=True, timeout=LOOKUP_TIMEOUT, check=True)
    except (subprocess.SubprocessError, OSError) as error:
        raise RuntimeError(f"{repo} could not be reached: {error}") from error
    if not result.stdout.strip():
        raise RuntimeError(f"{repo} has no branch {branch}")
    return result.stdout.split()[0]


def sources() -> dict[str, str]:
    """Lists what a build made now would be built from.

    Returns:
        The commit of this repository under "site", and the newest commit of each registry
        model's branch under "owner/name@branch".

    Raises:
        RuntimeError: If a model repository cannot be looked up.
    """
    found = {"site": os.environ.get("SITE_COMMIT", "")}
    for entry in ingest_models.parse_registry(ingest_models.REGISTRY_PATH):
        found[f"{entry['repo']}@{entry['branch']}"] = newest_commit(entry["repo"], entry["branch"])
    return found


def read_state() -> dict:
    """Reads what the release on show was built from.

    Returns:
        The saved record with "built", "release" and "sources", or an empty one if there is none.
    """
    if not os.path.isfile(STATE_PATH):
        return {}
    with open(STATE_PATH, encoding="utf-8") as handle:
        return json.load(handle)


def reason_to_build(state: dict, now_sources: dict[str, str], now: datetime.datetime) -> str:
    """Decides whether the site needs building.

    Args:
        state: The record from read_state().
        now_sources: The result of sources().
        now: The present time, in UTC.

    Returns:
        Why a build is needed, or an empty string if it is not.
    """
    if not state or not os.path.isdir(CURRENT_LINK):
        return "no release is on show"
    changed = sorted(name for name in set(state["sources"]) | set(now_sources)
                     if state["sources"].get(name) != now_sources.get(name))
    if changed:
        return "changed: " + ", ".join(changed)
    built = datetime.datetime.strptime(state["built"], TIME_FORMAT).replace(tzinfo=datetime.timezone.utc)
    if now - built > datetime.timedelta(hours=MAX_AGE_HOURS):
        return f"the release on show is more than {MAX_AGE_HOURS} hours old"
    return ""


def put_on_show(release: str) -> None:
    """Points the "current" link at a release in one step, so no request sees a half-made site.

    Args:
        release: Name of a folder in releases/.
    """
    staging = CURRENT_LINK + ".new"
    if os.path.lexists(staging):
        os.remove(staging)
    os.symlink(os.path.join("releases", release), staging)
    os.replace(staging, CURRENT_LINK)


def prune(keep: str) -> None:
    """Deletes all but the newest KEEP_RELEASES releases. The one on show is never deleted.

    Args:
        keep: Name of the release on show.
    """
    names = sorted(os.listdir(RELEASES_DIR), reverse=True)
    for name in names[KEEP_RELEASES:]:
        if name != keep:
            shutil.rmtree(os.path.join(RELEASES_DIR, name))


def notify(succeeded: bool) -> None:
    """Tells the address in NOTIFY_URL how the run ended. Does nothing if none is set.

    Args:
        succeeded: True if the run ended well.
    """
    url = os.environ.get("NOTIFY_URL", "").strip()
    if not url:
        return
    try:
        urllib.request.urlopen(url if succeeded else url.rstrip("/") + "/fail", timeout=NOTIFY_TIMEOUT).close()
    except OSError as error:
        print(f"warning: could not notify: {error}", file=sys.stderr)


def main() -> int:
    """Runs the script.

    Returns:
        0 if the site on show is up to date after the run, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="build even if nothing has changed")
    args = parser.parse_args()

    os.makedirs(RELEASES_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        now_sources = sources()
    except RuntimeError as error:
        print(f"FAIL {error}", file=sys.stderr)
        notify(False)
        return 1

    reason = "--force" if args.force else reason_to_build(read_state(), now_sources, now)
    if not reason:
        print("up to date; nothing built")
        notify(True)
        return 0

    release = now.strftime(TIME_FORMAT)
    out_dir = os.path.join(RELEASES_DIR, release)
    print(f"building release {release} ({reason})", flush=True)
    command = [sys.executable, BUILD_SCRIPT, "--out", out_dir, *shlex.split(os.environ.get("BUILD_FLAGS", ""))]
    if subprocess.run(command, cwd=REPO_ROOT).returncode != 0:
        shutil.rmtree(out_dir, ignore_errors=True)
        print("FAIL the build did not pass; the release on show is unchanged", file=sys.stderr)
        notify(False)
        return 1

    put_on_show(release)
    with open(STATE_PATH, "w", encoding="utf-8") as handle:
        json.dump({"built": release, "release": release, "sources": now_sources}, handle, indent=1)
    prune(release)
    print(f"release {release} is on show")
    notify(True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
