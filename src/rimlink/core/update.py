"""Asks GitHub for the latest version. Installing it is the job of setup.sh."""
import os
import re
import urllib.error
import urllib.request

from .paths import installed_commit, program_dir

COMMITS = "https://api.github.com/repos/Ex0danify/RimLink/commits/master"
CURRENT, AVAILABLE, UNPUBLISHED = "current", "available", "unpublished"
TIMEOUT = 15  # seconds


def script():
    """Returns None for a copy that setup.sh did not install."""
    path = program_dir() / "setup.sh"
    return path if installed_commit() and path.exists() else None


def _commit(url):
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github.sha",
                                                   "User-Agent": "RimLink"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
        text = answer.read(100).decode("ascii", "replace").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", text):
        raise ValueError("not a commit")
    return text


def look(installed):
    """Raises OSError or ValueError if GitHub gives no usable answer."""
    url = os.environ.get("RIMLINK_COMMIT_URL") or COMMITS
    latest = _commit(url)
    if latest == installed:
        return CURRENT
    if installed.endswith("-modified"):
        return UNPUBLISHED
    if installed == "unknown":
        return AVAILABLE
    try:
        _commit(url.rsplit("/", 1)[0] + "/" + installed)
    except urllib.error.HTTPError as error:
        if error.code in (404, 422):  # GitHub does not know it, so ours may be newer
            return UNPUBLISHED
        raise
    return AVAILABLE
