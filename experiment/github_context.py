"""Fetch project context from GitHub to enrich generation prompts.

File content strategy (cascade by size):
  1. Full file  — if <= FULL_FILE_LINE_LIMIT lines, send everything.
  2. PR diff    — if file is too large, fetch the diff for that file in the PR.
                  Used when diff <= DIFF_LINE_LIMIT lines.
  3. File header — fallback: first HEADER_LINES lines (package + imports).

Directory listing is always appended (grandparent dir → shows sibling packages).

All remote calls are cached in-memory so repeated (owner, repo, path) hits
within a run cost zero extra API requests.
"""

from __future__ import annotations

import base64
import json
import os
import re
from functools import lru_cache
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

_TOKEN = os.getenv("GITHUB_TOKEN", "")

FULL_FILE_LINE_LIMIT = 200
DIFF_LINE_LIMIT = 150
HEADER_LINES = 50  # lines kept after stripping the license header


# ---------------------------------------------------------------------------
# GitHub API helpers
# ---------------------------------------------------------------------------

def _get(url: str) -> dict | list | None:
    headers = {"Accept": "application/vnd.github.v3+json"}
    if _TOKEN:
        headers["Authorization"] = f"token {_TOKEN}"
    try:
        with urlopen(Request(url, headers=headers), timeout=10) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as e:
        if e.code in (403, 404, 451):
            return None
        raise
    except (URLError, OSError):
        return None


# ---------------------------------------------------------------------------
# Cached fetchers
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1024)
def _file_content(owner: str, repo: str, file_path: str) -> str | None:
    """Full decoded content of a file (cached)."""
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{file_path}"
    data = _get(url)
    if not isinstance(data, dict) or data.get("type") != "file":
        return None
    try:
        return base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
    except Exception:
        return None


@lru_cache(maxsize=1024)
def _pr_number(owner: str, repo: str, comment_id: str) -> int | None:
    """Resolve a PR review comment ID → PR number (cached)."""
    url = f"https://api.github.com/repos/{owner}/{repo}/pulls/comments/{comment_id}"
    data = _get(url)
    if not isinstance(data, dict):
        return None
    pr_url = data.get("pull_request_url", "")
    try:
        return int(pr_url.rstrip("/").split("/")[-1])
    except (ValueError, IndexError):
        return None


@lru_cache(maxsize=1024)
def _file_diff(owner: str, repo: str, pr_num: int, file_path: str) -> str | None:
    """Unified diff patch for a specific file in a PR (cached)."""
    url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_num}/files"
    data = _get(url)
    if not isinstance(data, list):
        return None
    for f in data:
        if f.get("filename") == file_path:
            return f.get("patch")
    return None


_DIR_MAX_ITEMS = 20  # max files shown per directory listing (dirs always included)


@lru_cache(maxsize=1024)
def _directory_listing(owner: str, repo: str, dir_path: str) -> tuple[str, ...] | None:
    """Sorted item names in a GitHub directory (cached).

    Returns a tuple where the last element is a sentinel "...N more" when
    the directory has more files than _DIR_MAX_ITEMS (subdirs are never capped).
    """
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{dir_path}"
    data = _get(url)
    if not isinstance(data, list):
        return None

    dirs = sorted(item["name"] for item in data if item["type"] == "dir")
    files = sorted(item["name"] for item in data if item["type"] != "dir")

    shown_files = files[:_DIR_MAX_ITEMS]
    hidden = len(files) - len(shown_files)
    result = dirs + shown_files
    if hidden:
        result.append(f"... and {hidden} more files")
    return tuple(result)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_project_context(
    owner: str,
    repo: str,
    file_path: str,
    comment_id: str = "",
) -> str | None:
    """Return a formatted context string for prompt injection, or None.

    Cascades through three strategies to pick the most informative
    file content that fits within token budget:
      full file → PR diff → file header (first 40 lines)
    """
    if not (owner and repo and file_path):
        return None

    parts: list[str] = []

    # ── File content (cascade) ────────────────────────────────────────────
    content = _file_content(owner, repo, file_path)
    if content:
        lines = content.splitlines()

        if len(lines) <= FULL_FILE_LINE_LIMIT:
            parts.append(f"File content:\n```java\n{content.strip()}\n```")
        else:
            diff = _try_diff(owner, repo, file_path, comment_id)

            if diff and len(diff.splitlines()) <= DIFF_LINE_LIMIT:
                parts.append(f"File diff (PR changes):\n```diff\n{diff}\n```")
            else:
                header = _meaningful_header(lines, HEADER_LINES)
                parts.append(f"File header (package + imports):\n```java\n{header}\n```")

    # ── Directory listings ────────────────────────────────────────────────
    path = PurePosixPath(file_path)

    # Parent dir: files in the same package (e.g. concrete implementations)
    parent_dir = str(path.parent) if len(path.parts) >= 2 else None
    if parent_dir:
        items = _directory_listing(owner, repo, parent_dir)
        if items:
            items_str = "\n".join(f"  - {name}" for name in items)
            parts.append(f"Files in same package ({parent_dir}/):\n{items_str}")

    # Grandparent dir: sibling packages (e.g. dao/, service/, controller/)
    grandparent_dir = str(path.parent.parent) if len(path.parts) >= 3 else None
    if grandparent_dir and grandparent_dir != parent_dir:
        items = _directory_listing(owner, repo, grandparent_dir)
        if items:
            items_str = "\n".join(f"  - {name}" for name in items)
            parts.append(f"Package structure ({grandparent_dir}/):\n{items_str}")

    return "\n\n".join(parts) if parts else None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _try_diff(owner: str, repo: str, file_path: str, comment_id: str) -> str | None:
    if not comment_id:
        return None
    # Normalize "1015991707.0" → "1015991707" (happens when CSV was written by pandas)
    try:
        comment_id = str(int(float(comment_id)))
    except (ValueError, TypeError):
        return None
    pr_num = _pr_number(owner, repo, comment_id)
    if pr_num is None:
        return None
    return _file_diff(owner, repo, pr_num, file_path)


def _meaningful_header(lines: list[str], n: int) -> str:
    """Return up to n lines starting from the 'package' declaration.

    Skips leading license/Javadoc blocks so the token budget is used on
    actual package and import statements rather than boilerplate.
    Falls back to the first n lines if no package declaration is found.
    """
    for i, line in enumerate(lines):
        if re.match(r"^\s*package\s+", line):
            return "\n".join(lines[i : i + n])
    return "\n".join(lines[:n])
