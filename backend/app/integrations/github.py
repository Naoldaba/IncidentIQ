"""Read-only GitHub client (SRS §7.1, §8.2, FR-19/20).

Phase 4 needs real repository context for the Repository Intelligence Agent:
commits, pull requests, and changed-file summaries around an incident (FR-19).
This module is the **backend-owned** GitHub access point — the token is read from
server-side settings and never reaches an agent or the browser (§8.2, NFR-01).
Requests use a timeout and least-privilege read scope (§8.2); responses are
normalized and **size-limited/redacted** before they enter the investigation
context (§6.7), because commit messages and PR bodies are untrusted content that
must not drive tool permissions (prompt-injection treatment, §8.2).

Two interchangeable backends satisfy the same ``GitHubClient`` protocol:

  - :class:`HttpGitHubClient` — live ``api.github.com`` access when a token is
    configured.
  - :class:`FixtureGitHubClient` — reads the repo's bundled example fixtures so the
    core demo runs **without a paid plan or live credentials** (§8.1). Changes it
    returns are clearly sourced from fixtures.

Correlation of a change with an incident is a *signal, not proof* (§13.3); this
module only retrieves and normalizes — the agent reasons, and never presents a
change as a confirmed cause.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import httpx

from app.logging_config import get_logger

logger = get_logger("incidentiq.github")

# Bounds applied to every normalized change before it reaches an agent (§6.7).
_MAX_TITLE_CHARS = 300
_MAX_FILES = 25
_DEFAULT_LIMIT = 30
_HTTP_TIMEOUT_SECONDS = 10.0

CHANGE_COMMIT = "commit"
CHANGE_PULL_REQUEST = "pull_request"


@dataclass(frozen=True)
class RepoChange:
    """One normalized, size-limited code change (commit or PR)."""

    change_type: str
    external_id: str
    title: str | None
    author: str | None
    url: str | None
    changed_at: datetime | None
    changed_files: tuple[dict, ...] = field(default_factory=tuple)
    repo_full_name: str = ""


def _truncate(text: str | None) -> str | None:
    if text is None:
        return None
    text = text.strip()
    return text if len(text) <= _MAX_TITLE_CHARS else text[: _MAX_TITLE_CHARS - 1] + "…"


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        # GitHub timestamps are ISO-8601 with a trailing Z.
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _normalize_files(raw_files: list | None) -> tuple[dict, ...]:
    """Keep only file name + status + counts, bounded (§6.7). Never raw diffs."""
    out: list[dict] = []
    for f in (raw_files or [])[:_MAX_FILES]:
        if not isinstance(f, dict):
            continue
        out.append(
            {
                "filename": str(f.get("filename", ""))[:255],
                "status": str(f.get("status", ""))[:32],
                "additions": int(f.get("additions") or 0),
                "deletions": int(f.get("deletions") or 0),
            }
        )
    return tuple(out)


def _repo_from_url(url: str | None) -> str | None:
    """Derive ``owner/repo`` from a github.com html_url."""
    if not url:
        return None
    marker = "github.com/"
    idx = url.find(marker)
    if idx == -1:
        return None
    parts = url[idx + len(marker) :].split("/")
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return None


def normalize_commit(raw: dict, repo_full_name: str) -> RepoChange:
    commit = raw.get("commit") or {}
    author = (commit.get("author") or {}).get("name") or (
        (raw.get("author") or {}).get("login") if isinstance(raw.get("author"), dict) else None
    )
    return RepoChange(
        change_type=CHANGE_COMMIT,
        external_id=str(raw.get("sha", ""))[:255],
        title=_truncate(commit.get("message")),
        author=author,
        url=raw.get("html_url"),
        changed_at=_parse_dt((commit.get("author") or {}).get("date")),
        changed_files=_normalize_files(raw.get("files")),
        repo_full_name=repo_full_name,
    )


def normalize_pull_request(raw: dict, repo_full_name: str) -> RepoChange:
    changed_at = _parse_dt(raw.get("merged_at")) or _parse_dt(raw.get("updated_at")) or _parse_dt(
        raw.get("created_at")
    )
    return RepoChange(
        change_type=CHANGE_PULL_REQUEST,
        external_id=str(raw.get("number", "")),
        title=_truncate(raw.get("title")),
        author=(raw.get("user") or {}).get("login") if isinstance(raw.get("user"), dict) else None,
        url=raw.get("html_url"),
        changed_at=changed_at,
        changed_files=(),  # PR file list needs a second call; omitted (§6.7 bound)
        repo_full_name=repo_full_name,
    )


def _within_window(
    change: RepoChange, since: datetime | None, until: datetime | None
) -> bool:
    if change.changed_at is None:
        return True  # keep undated changes; the agent notes the limitation
    at = change.changed_at
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    if since and at < since:
        return False
    if until and at > until:
        return False
    return True


class GitHubClient(Protocol):
    """Read-only repository access the Repository Intelligence Agent depends on."""

    source: str

    def list_recent_changes(
        self,
        repo_full_name: str,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = _DEFAULT_LIMIT,
    ) -> list[RepoChange]:
        ...


class HttpGitHubClient:
    """Live GitHub REST access with a server-side token (§8.2)."""

    source = "github"

    def __init__(self, token: str, *, base_url: str = "https://api.github.com") -> None:
        self._token = token
        self._base_url = base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        # Least-privilege read access; a generic client identity (never the user's
        # identity or email) is sent per our privacy rules.
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "IncidentIQ",
        }

    def list_recent_changes(
        self,
        repo_full_name: str,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = _DEFAULT_LIMIT,
    ) -> list[RepoChange]:
        changes: list[RepoChange] = []
        params_commits: dict[str, str] = {"per_page": str(min(limit, 100))}
        if since:
            params_commits["since"] = since.astimezone(timezone.utc).isoformat()
        if until:
            params_commits["until"] = until.astimezone(timezone.utc).isoformat()
        try:
            with httpx.Client(timeout=_HTTP_TIMEOUT_SECONDS) as http:
                commits = http.get(
                    f"{self._base_url}/repos/{repo_full_name}/commits",
                    headers=self._headers(),
                    params=params_commits,
                )
                if commits.status_code == 200:
                    for raw in commits.json()[:limit]:
                        changes.append(normalize_commit(raw, repo_full_name))
                else:
                    logger.warning(
                        "GitHub commits fetch for %s returned %s.",
                        repo_full_name,
                        commits.status_code,
                    )

                prs = http.get(
                    f"{self._base_url}/repos/{repo_full_name}/pulls",
                    headers=self._headers(),
                    params={"state": "all", "sort": "updated", "direction": "desc",
                            "per_page": str(min(limit, 100))},
                )
                if prs.status_code == 200:
                    for raw in prs.json()[:limit]:
                        change = normalize_pull_request(raw, repo_full_name)
                        if _within_window(change, since, until):
                            changes.append(change)
        except httpx.HTTPError as exc:
            # Bounded, non-fatal: retrieval failing must never lose the incident or
            # crash the investigation (NFR-03). The agent reports what it has.
            logger.warning("GitHub retrieval for %s failed: %s", repo_full_name, exc)

        return changes[:limit]


class FixtureGitHubClient:
    """Fixtures-backed client so the demo runs without live credentials (§8.1)."""

    source = "fixture"

    def __init__(self, fixtures_dir: Path) -> None:
        self._dir = fixtures_dir

    def _load(self, name: str) -> list:
        path = self._dir / name
        if not path.exists():
            return []
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []

    def list_recent_changes(
        self,
        repo_full_name: str,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = _DEFAULT_LIMIT,
    ) -> list[RepoChange]:
        changes: list[RepoChange] = []
        for raw in self._load("commits.example.json"):
            if _repo_from_url(raw.get("html_url")) != repo_full_name:
                continue
            changes.append(normalize_commit(raw, repo_full_name))
        for raw in self._load("pull_requests.example.json"):
            if _repo_from_url(raw.get("html_url")) != repo_full_name:
                continue
            changes.append(normalize_pull_request(raw, repo_full_name))
        changes = [c for c in changes if _within_window(c, since, until)]
        return changes[:limit]
