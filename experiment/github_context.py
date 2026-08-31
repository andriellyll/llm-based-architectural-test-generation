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
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import dotenv
dotenv.load_dotenv(Path(__file__).parent.parent / ".env")

FULL_FILE_LINE_LIMIT = 200  # max lines shown in any file/diff section


# ---------------------------------------------------------------------------
# GitHub API helpers
# ---------------------------------------------------------------------------

def _get(url: str) -> dict | list | None:
    token = os.getenv("GITHUB_TOKEN", "")
    headers = {"Accept": "application/vnd.github.v3+json"}
    if token:
        headers["Authorization"] = f"token {token}"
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
_MAX_REFERENCED_CLASSES = 2  # cap on extra class files fetched from comment mentions


@lru_cache(maxsize=1024)
def _raw_dir_contents(owner: str, repo: str, dir_path: str) -> tuple[tuple[str, str], ...] | None:
    """All (name, type) pairs in a GitHub directory, cached.

    Kept separate from the display helper so both the capped listing and
    the uncapped class lookup share the same single API call.
    """
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{dir_path}"
    data = _get(url)
    if not isinstance(data, list):
        return None
    return tuple((item["name"], item["type"]) for item in data)


def _directory_listing(owner: str, repo: str, dir_path: str) -> tuple[str, ...] | None:
    """Sorted item names for display (dirs always included; files capped at _DIR_MAX_ITEMS)."""
    raw = _raw_dir_contents(owner, repo, dir_path)
    if raw is None:
        return None

    dirs = sorted(name for name, t in raw if t == "dir")
    files = sorted(name for name, t in raw if t != "dir")

    shown_files = files[:_DIR_MAX_ITEMS]
    hidden = len(files) - len(shown_files)
    result = dirs + shown_files
    if hidden:
        result.append(f"... and {hidden} more files")
    return tuple(result)


def _java_file_set(owner: str, repo: str, dir_path: str) -> frozenset[str] | None:
    """All .java filenames in a directory (uncapped), for class name lookup."""
    raw = _raw_dir_contents(owner, repo, dir_path)
    if raw is None:
        return None
    return frozenset(name for name, t in raw if t != "dir" and name.endswith(".java"))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_project_context(
    owner: str,
    repo: str,
    file_path: str,
    comment_id: str = "",
    comment: str = "",
) -> str | None:
    """Return a formatted context string for prompt injection, or None.

    Cascades through three strategies to pick the most informative
    file content that fits within token budget:
      full file → PR diff → file header (first HEADER_LINES lines)

    If `comment` is provided, class names mentioned in the comment are
    looked up in the directory listings; any found are fetched and appended.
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

            if diff:
                diff_lines = diff.splitlines()
                shown = "\n".join(diff_lines[:FULL_FILE_LINE_LIMIT])
                extra = len(diff_lines) - FULL_FILE_LINE_LIMIT
                suffix = f"\n... ({extra} more lines not shown)" if extra > 0 else ""
                parts.append(f"File diff (PR changes):\n```diff\n{shown}{suffix}\n```")
            else:
                truncated = _meaningful_header(lines, FULL_FILE_LINE_LIMIT)
                parts.append(f"File content (truncated at {FULL_FILE_LINE_LIMIT} lines):\n```java\n{truncated}\n```")

    # ── Directory listings ────────────────────────────────────────────────
    path = PurePosixPath(file_path)

    # Parent dir: files in the same package (e.g. concrete implementations)
    parent_dir = str(path.parent) if len(path.parts) >= 2 else None
    parent_items: tuple[str, ...] | None = None
    if parent_dir:
        parent_items = _directory_listing(owner, repo, parent_dir)
        if parent_items:
            items_str = "\n".join(f"  - {name}" for name in parent_items)
            parts.append(f"Files in same package ({parent_dir}/):\n{items_str}")

    # Grandparent dir: sibling packages (e.g. dao/, service/, controller/)
    grandparent_dir = str(path.parent.parent) if len(path.parts) >= 3 else None
    grand_items: tuple[str, ...] | None = None
    if grandparent_dir and grandparent_dir != parent_dir:
        grand_items = _directory_listing(owner, repo, grandparent_dir)
        if grand_items:
            items_str = "\n".join(f"  - {name}" for name in grand_items)
            parts.append(f"Package structure ({grandparent_dir}/):\n{items_str}")

    # ── Referenced classes ────────────────────────────────────────────────
    if comment:
        class_names = _extract_class_names(comment)
        already_fetched: set[str] = {file_path}
        found_classes: list[tuple[str, str]] = []

        for dir_path in [parent_dir, grandparent_dir]:
            if not dir_path:
                continue
            java_files = _java_file_set(owner, repo, dir_path)
            if not java_files:
                continue
            for class_name, class_file_path in _find_classes_in_listing(class_names, java_files, dir_path):
                if class_file_path not in already_fetched and len(found_classes) < _MAX_REFERENCED_CLASSES:
                    found_classes.append((class_name, class_file_path))
                    already_fetched.add(class_file_path)

        for class_name, class_file_path in found_classes:
            class_content = _file_content(owner, repo, class_file_path)
            if class_content:
                cls_lines = class_content.splitlines()
                if len(cls_lines) <= FULL_FILE_LINE_LIMIT:
                    parts.append(f"Referenced class {class_name}:\n```java\n{class_content.strip()}\n```")
                else:
                    truncated = _meaningful_header(cls_lines, FULL_FILE_LINE_LIMIT)
                    parts.append(f"Referenced class {class_name} (truncated at {FULL_FILE_LINE_LIMIT} lines):\n```java\n{truncated}\n```")

    return "\n\n".join(parts) if parts else None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _extract_class_names(comment: str) -> list[str]:
    """Extract candidate Java class names from a PR comment text.

    Backtick-quoted identifiers are checked first (highest signal), then
    plain CamelCase words.  False positives are harmless — they just won't
    match any file in the directory listing.
    """
    seen: set[str] = set()
    result: list[str] = []

    def _add(name: str) -> None:
        if name not in seen:
            seen.add(name)
            result.append(name)

    for m in re.finditer(r'`([A-Z][A-Za-z0-9]+)`', comment):
        _add(m.group(1))

    for m in re.finditer(r'\b([A-Z][A-Za-z0-9]{2,})\b', comment):
        _add(m.group(1))

    return result


def _find_classes_in_listing(
    class_names: list[str],
    java_files: frozenset[str],
    dir_path: str,
) -> list[tuple[str, str]]:
    """Return (class_name, full_file_path) pairs for names found in java_files.

    java_files is the complete (uncapped) set of .java filenames in dir_path,
    so class names are not missed due to the display cap.
    """
    return [
        (name, f"{dir_path}/{name}.java")
        for name in class_names
        if f"{name}.java" in java_files
    ]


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
