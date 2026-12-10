"""Checks GitHub Releases for a newer version (no personal data is sent)."""
from __future__ import annotations

import json
import urllib.request

from . import GITHUB_REPO, __version__


def _ver(v: str) -> tuple:
    parts = []
    for p in v.lstrip("vV").split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts)


def check_for_update() -> str:
    if not GITHUB_REPO:
        return f"You are running version {__version__}. Update checks are not configured yet."
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "TraderAssist-updater",
                                                   "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return f"Could not check for updates: {e}"
    latest = data.get("tag_name", "")
    if latest and _ver(latest) > _ver(__version__):
        return (f"Version {latest} is available (you have {__version__}).\n\n"
                f"Download it from:\n{data.get('html_url', '')}")
    return f"You have the latest version ({__version__})."
