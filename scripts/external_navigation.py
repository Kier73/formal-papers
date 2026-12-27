#!/usr/bin/env python3
"""Bounded, read-only GitHub source discovery with provenance-preserving output."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API_ROOT = "https://api.github.com"
USER_AGENT = "Kier73-External-Navigation/0.1"
MAX_RESPONSE_BYTES = 1_000_000
MAX_README_EXCERPT = 1_200
MAX_ATTEMPTS = 5
RETRYABLE = {408, 429, 500, 502, 503, 504}
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class NavigationError(RuntimeError):
    """Raised when a source cannot be safely or completely inspected."""


class SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject redirects outside the GitHub API host and HTTPS."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https" or parsed.netloc.lower() != "api.github.com":
            raise NavigationError("redirect rejected: destination is outside api.github.com")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _request_json(url: str, token: str | None = None) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.netloc.lower() != "api.github.com" or not parsed.path.startswith("/repos/") or parsed.username or parsed.password or parsed.fragment:
        raise NavigationError("only HTTPS GitHub repository API requests are permitted")

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    opener = urllib.request.build_opener(SameHostRedirectHandler())
    for attempt in range(MAX_ATTEMPTS):
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with opener.open(request, timeout=20) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise NavigationError("response exceeded the 1 MB safety limit")
                payload = json.loads(raw.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise NavigationError("expected a JSON object from GitHub API")
                return payload
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRYABLE or attempt == MAX_ATTEMPTS - 1:
                raise NavigationError(f"GitHub API returned HTTP {exc.code}") from exc
            retry_after = exc.headers.get("Retry-After", "")
            delay = min(8, int(retry_after)) if retry_after.isdigit() else min(8, 2**attempt)
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == MAX_ATTEMPTS - 1:
                raise NavigationError(f"GitHub API request failed: {exc}") from exc
            time.sleep(min(8, 2**attempt))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NavigationError("GitHub API returned invalid UTF-8 JSON") from exc

    raise NavigationError("request attempts exhausted")


def _readme_record(repository: str, token: str | None, commit_sha: str) -> dict[str, Any]:
    owner, name = repository.split("/", 1)
    path = urllib.parse.quote("README.md", safe="")
    payload = _request_json(f"{API_ROOT}/repos/{owner}/{name}/contents/{path}?ref={commit_sha}", token)
    if payload.get("type") != "file" or payload.get("encoding") != "base64":
        raise NavigationError(f"{repository}: README.md was not returned as a base64 file")
    encoded = payload.get("content")
    if not isinstance(encoded, str):
        raise NavigationError(f"{repository}: README.md content is missing")
    try:
        raw = base64.b64decode("".join(encoded.split()), validate=True)
        readme = raw.decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise NavigationError(f"{repository}: README.md could not be decoded") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise NavigationError(f"{repository}: README.md exceeded the 1 MB safety limit")

    excerpt = " ".join(line.strip() for line in readme.splitlines() if line.strip() and not line.lstrip().startswith("!") )
    return {
        "path": "README.md",
        "blob_sha": payload.get("sha"),
        "observed_commit": commit_sha,
        "size_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "excerpt": excerpt[:MAX_README_EXCERPT],
    }


def inspect_source(source: dict[str, Any], token: str | None = None) -> dict[str, Any]:
    repository = source.get("repository")
    if not isinstance(repository, str) or not REPOSITORY_RE.fullmatch(repository) or any(part in {".", ".."} for part in repository.split("/")):
        raise NavigationError("source repository must use safe owner/name syntax")
    owner, name = repository.split("/", 1)

    metadata = _request_json(f"{API_ROOT}/repos/{owner}/{name}", token)
    if metadata.get("full_name", "").lower() != repository.lower():
        raise NavigationError(f"{repository}: API returned a different repository identity")
    if metadata.get("private") is True:
        raise NavigationError(f"{repository}: private repositories are not accepted by this public-source index")

    branch = metadata.get("default_branch")
    if not isinstance(branch, str) or not branch:
        raise NavigationError(f"{repository}: default branch is unavailable")
    encoded_branch = urllib.parse.quote(branch, safe="")
    commit = _request_json(f"{API_ROOT}/repos/{owner}/{name}/commits/{encoded_branch}", token)
    commit_sha = commit.get("sha")
    if not isinstance(commit_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", commit_sha):
        raise NavigationError(f"{repository}: default-branch commit SHA is invalid")

    readme = _readme_record(repository, token, commit_sha)
    license_info = metadata.get("license") or {}
    return {
        "source_id": source.get("id"),
        "source_kind": source.get("kind"),
        "description": source.get("description"),
        "repository": repository,
        "upstream_repository": source.get("upstream"),
        "local_fork_repository": source.get("local_fork"),
        "repository_url": metadata.get("html_url"),
        "visibility": "public",
        "default_branch": branch,
        "observed_commit": commit_sha,
        "last_pushed_at": metadata.get("pushed_at"),
        "license": {
            "spdx_id": license_info.get("spdx_id"),
            "name": license_info.get("name"),
        },
        "stars_at_observation": metadata.get("stargazers_count"),
        "readme": readme,
        "assessment": {
            "status": "unreviewed",
            "proof_status": "not_assessed",
            "semantic_fidelity": "not_assessed",
            "note": "Repository discovery and README inspection do not verify mathematical claims or proof correctness.",
        },
    }


def load_manifest(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NavigationError(f"cannot read source manifest: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema") != "kier73.external-navigation.sources.v1":
        raise NavigationError("unsupported source manifest schema")
    sources = payload.get("sources")
    if not isinstance(sources, list) or not sources:
        raise NavigationError("source manifest must contain a non-empty sources array")
    ids = [item.get("id") for item in sources if isinstance(item, dict)]
    if len(ids) != len(sources) or any(not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", value) for value in ids) or len(set(ids)) != len(ids):
        raise NavigationError("every source must be an object with a valid, unique id")
    repositories = {item.get("repository") for item in sources}
    for item in sources:
        repository = item.get("repository")
        if not isinstance(repository, str) or not REPOSITORY_RE.fullmatch(repository) or any(part in {".", ".."} for part in repository.split("/")):
            raise NavigationError("every source must contain a safe owner/name repository identifier")
        for relation in ("upstream", "local_fork"):
            target = item.get(relation)
            if target is not None and (not isinstance(target, str) or target not in repositories):
                raise NavigationError(f"{relation} must reference a repository present in the source manifest")
    return sources


def build_index(manifest: Path, token: str | None = None) -> dict[str, Any]:
    sources = load_manifest(manifest)
    records = []
    failures = []
    for source in sources:
        try:
            records.append(inspect_source(source, token))
        except NavigationError as exc:
            failures.append({"source_id": source.get("id"), "error": str(exc)})

    observed_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    index = {
        "schema": "kier73.external-navigation.index.v1",
        "observed_at": observed_at,
        "mode": "read_only",
        "source_count": len(sources),
        "successful_sources": len(records),
        "failed_sources": len(failures),
        "sources": records,
        "failures": failures,
    }
    canonical = json.dumps(index, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    index["index_sha256"] = hashlib.sha256(canonical).hexdigest()
    return index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="config/external-sources.json")
    parser.add_argument("--output", default="external-navigation-index.json")
    args = parser.parse_args(argv)

    try:
        index = build_index(Path(args.manifest), os.environ.get("GITHUB_TOKEN"))
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({
            "output": str(output),
            "source_count": index["source_count"],
            "successful_sources": index["successful_sources"],
            "failed_sources": index["failed_sources"],
            "index_sha256": index["index_sha256"],
        }, indent=2))
        return 0 if index["failed_sources"] == 0 else 1
    except NavigationError as exc:
        print(f"external navigation failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
