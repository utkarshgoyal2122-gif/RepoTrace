import asyncio
import base64
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
import re
import time
from urllib.parse import unquote, urlparse

import httpx
from .config import settings


class InvalidRepositoryURL(ValueError):
    pass


class GitHubRateLimitError(RuntimeError):
    """Raised when GitHub primary or secondary API rate limit is reached."""

    def __init__(
        self,
        message: str,
        *,
        remaining: int | None = 0,
        limit: int | None = None,
        reset_timestamp: int | None = None,
        retry_after: int | None = None,
        is_secondary: bool = False,
    ):
        super().__init__(message)
        self.remaining = remaining
        self.limit = limit
        self.reset_timestamp = reset_timestamp
        self.retry_after = retry_after
        self.is_secondary = is_secondary
        self.reset_iso = (
            datetime.fromtimestamp(reset_timestamp, tz=timezone.utc).isoformat().replace("+00:00", "Z")
            if reset_timestamp
            else None
        )


class GitHubAuthError(PermissionError):
    """Raised on HTTP 401 authentication failure."""


class GitHubForbiddenError(PermissionError):
    """Raised on HTTP 403 non-rate-limit access denial."""


class GitHubNotFoundError(LookupError):
    """Raised on HTTP 404 missing or inaccessible resource."""


class GitHubNetworkError(ConnectionError):
    """Raised on transient network or 5xx upstream errors."""


class GitHubAPIError(Exception):
    """Raised on non-rate-limit unexpected HTTP status codes from GitHub."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ParsedRepository:
    owner: str
    name: str
    canonical_url: str
    ref_type: str | None = None
    ref_value: str | None = None


def normalize_github_url(raw_url: str) -> ParsedRepository:
    value = raw_url.strip()
    if not value:
        raise InvalidRepositoryURL("Enter a GitHub repository URL.")
    if value.startswith("github.com/") or value.startswith("www.github.com/"):
        value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        raise InvalidRepositoryURL("Please enter a URL from github.com.")
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        raise InvalidRepositoryURL("A repository URL must include an owner and repository name.")
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    valid = re.compile(r"^[A-Za-z0-9_.-]+$")
    if not valid.fullmatch(owner) or not valid.fullmatch(repo) or owner in {".", ".."} or repo in {".", ".."}:
        raise InvalidRepositoryURL("The owner or repository name contains invalid characters.")
    ref_type = ref_value = None
    if len(parts) > 2:
        if len(parts) >= 4 and parts[2] in {"tree", "blob", "commit"}:
            ref_type, ref_value = parts[2], "/".join(parts[3:]) or None
            if not ref_value:
                raise InvalidRepositoryURL("The branch, file, or commit reference is incomplete.")
        else:
            raise InvalidRepositoryURL("That GitHub URL is not a supported repository, branch, or commit URL.")
    return ParsedRepository(owner, repo, f"https://github.com/{owner}/{repo}", ref_type, ref_value)


_CACHE_MAX_ENTRIES = 1024
_RESPONSE_CACHE: OrderedDict[tuple, tuple[float, object, dict]] = OrderedDict()
_INFLIGHT: dict[tuple, asyncio.Future] = {}
_RATE_LIMIT_STATE: dict[str, int | str | None] = {
    "limit": None,
    "remaining": None,
    "used": None,
    "reset": None,
    "reset_iso": None,
    "updated_at": None,
}


def get_rate_limit_state() -> dict:
    return dict(_RATE_LIMIT_STATE)


def clear_github_cache() -> None:
    _RESPONSE_CACHE.clear()
    _INFLIGHT.clear()


def invalidate_repo_cache(owner: str, name: str) -> None:
    prefix = f"repos/{owner.lower()}/{name.lower()}"
    keys_to_remove = [
        k for k in list(_RESPONSE_CACHE.keys())
        if isinstance(k[0], str) and (
            k[0].lower() == prefix
            or k[0].lower().startswith(prefix + "/")
            or (k[0].lower() == "search/issues" and f"repo:{owner.lower()}/{name.lower()}" in str(k[1]).lower())
        )
    ]
    for k in keys_to_remove:
        _RESPONSE_CACHE.pop(k, None)


def _ttl_for_path(path: str) -> int:
    low = path.lower().strip("/")
    if "/git/blobs/" in low:
        return 900
    if "/commits/" in low and len(low.split("/")) >= 5:
        return 600
    if low.endswith("/commits") or low.startswith("search/") or low.endswith("/forks"):
        return 120
    return 300


def _parse_int_header(headers, name: str) -> int | None:
    raw = headers.get(name)
    if raw is None:
        return None
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _parse_link_has_next(link_header: str | None) -> bool | None:
    if not link_header:
        return None
    return 'rel="next"' in link_header


def _format_rate_limit_message(
    *,
    remaining: int | None,
    limit: int | None,
    reset_ts: int | None,
    retry_after: int | None,
    is_secondary: bool,
) -> str:
    now_ts = int(time.time())
    parts = []
    if is_secondary:
        parts.append("GitHub secondary API rate limit reached due to high request frequency.")
    else:
        quota = f" ({remaining}/{limit} remaining)" if (remaining is not None and limit is not None) else ""
        parts.append(f"GitHub API rate limit reached{quota}.")

    if retry_after and retry_after > 0:
        mins = max(1, (retry_after + 59) // 60)
        parts.append(f"Please try again in about {retry_after} seconds (~{mins} min).")
    elif reset_ts:
        reset_dt = datetime.fromtimestamp(reset_ts, tz=timezone.utc)
        wait_sec = max(0, reset_ts - now_ts)
        if wait_sec > 0:
            mins = max(1, (wait_sec + 59) // 60)
            parts.append(f"Rate limit resets at {reset_dt.strftime('%Y-%m-%d %H:%M UTC')} (in ~{mins} min).")
        else:
            parts.append(f"Rate limit reset time: {reset_dt.strftime('%Y-%m-%d %H:%M UTC')}.")
    else:
        parts.append("Please wait a few minutes before retrying.")

    if not settings.github_token:
        parts.append("Configure GITHUB_TOKEN on the backend to raise the limit from 60 to 5,000 requests/hour.")
    return " ".join(parts)


def _update_rate_limit_state(headers) -> dict:
    limit = _parse_int_header(headers, "X-RateLimit-Limit")
    remaining = _parse_int_header(headers, "X-RateLimit-Remaining")
    used = _parse_int_header(headers, "X-RateLimit-Used")
    reset = _parse_int_header(headers, "X-RateLimit-Reset")
    if limit is not None:
        _RATE_LIMIT_STATE["limit"] = limit
    if remaining is not None:
        _RATE_LIMIT_STATE["remaining"] = remaining
    if used is not None:
        _RATE_LIMIT_STATE["used"] = used
    if reset is not None:
        _RATE_LIMIT_STATE["reset"] = reset
        _RATE_LIMIT_STATE["reset_iso"] = (
            datetime.fromtimestamp(reset, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        )
    if any(v is not None for v in (limit, remaining, used, reset)):
        _RATE_LIMIT_STATE["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "limit": limit,
        "remaining": remaining,
        "used": used,
        "reset": reset,
        "retry_after": _parse_int_header(headers, "Retry-After"),
        "link_has_next": _parse_link_has_next(headers.get("Link")),
    }


def _cache_key(path: str, params: dict | None, raw: bool) -> tuple:
    clean_path = path.lstrip("/")
    norm_params = tuple(sorted((str(k), str(v)) for k, v in (params or {}).items() if v is not None))
    return (clean_path, norm_params, bool(raw))


def _cache_get(key: tuple) -> tuple[object, dict] | None:
    entry = _RESPONSE_CACHE.get(key)
    if not entry:
        return None
    expires_at, data, meta = entry
    if time.monotonic() >= expires_at:
        _RESPONSE_CACHE.pop(key, None)
        return None
    _RESPONSE_CACHE.move_to_end(key)
    return data, meta


def _cache_set(key: tuple, data: object, meta: dict, ttl: int) -> None:
    if ttl <= 0:
        return
    _RESPONSE_CACHE[key] = (time.monotonic() + ttl, data, meta)
    _RESPONSE_CACHE.move_to_end(key)
    while len(_RESPONSE_CACHE) > _CACHE_MAX_ENTRIES:
        _RESPONSE_CACHE.popitem(last=False)


class GitHubClient:
    def __init__(self):
        self.headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "RepoTrace/1.0",
        }
        if settings.github_token:
            self.headers["Authorization"] = f"Bearer {settings.github_token}"
        self.base = settings.github_api_base.rstrip("/")

    @staticmethod
    def _validate_path(path: str) -> str:
        decoded = unquote(str(path))
        if (
            not decoded
            or decoded.startswith(("/", "\\"))
            or "\\" in decoded
            or any(part in {".", ".."} for part in decoded.split("/"))
            or any(ord(ch) < 32 for ch in decoded)
            or "?" in decoded
            or "#" in decoded
            or "://" in decoded
        ):
            raise ValueError("Invalid GitHub API resource path.")
        return str(path).lstrip("/")

    async def get_with_meta(
        self,
        path: str,
        params: dict | None = None,
        raw: bool = False,
        use_cache: bool = True,
    ) -> tuple[object, dict]:
        clean_path = self._validate_path(path)
        key = _cache_key(clean_path, params, raw)

        if use_cache:
            cached = _cache_get(key)
            if cached is not None:
                return cached

        if use_cache and key in _INFLIGHT:
            return await _INFLIGHT[key]

        loop = asyncio.get_running_loop()
        future: asyncio.Future | None = None
        if use_cache:
            future = loop.create_future()
            _INFLIGHT[key] = future

        try:
            data, meta = await self._execute_get(clean_path, params=params, raw=raw)
            if use_cache:
                _cache_set(key, data, meta, _ttl_for_path(clean_path))
            if future is not None and not future.done():
                future.set_result((data, meta))
            return data, meta
        except BaseException as exc:
            if future is not None and not future.done():
                future.set_exception(exc)
                future.exception()  # Prevent 'Future exception was never retrieved' if no waiters joined
            raise
        finally:
            if use_cache and _INFLIGHT.get(key) is future:
                _INFLIGHT.pop(key, None)

    async def _execute_get(
        self,
        clean_path: str,
        params: dict | None = None,
        raw: bool = False,
    ) -> tuple[object, dict]:
        url = f"{self.base}/{clean_path}"
        response = None
        last_exc: Exception | None = None

        for attempt in range(2):
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(20.0, connect=6.0),
                    follow_redirects=False,
                ) as client:
                    response = await client.get(url, headers=self.headers, params=params)
                if response.status_code in (502, 503, 504) and attempt == 0:
                    await asyncio.sleep(0.5)
                    continue
                break
            except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as exc:
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(0.5)
                    continue
                raise GitHubNetworkError(
                    "Could not reach GitHub due to a temporary network error. Please try again."
                ) from exc
            except httpx.RequestError as exc:
                raise GitHubNetworkError(
                    "Could not reach GitHub. Check your network connection and try again."
                ) from exc

        if response is None:
            raise GitHubNetworkError("Could not reach GitHub. Please try again.") from last_exc

        meta = _update_rate_limit_state(response.headers)
        status = response.status_code

        if status == 404:
            raise GitHubNotFoundError("Repository or requested resource was not found or is not publicly accessible.")

        if status == 401:
            raise GitHubAuthError("GitHub authentication token is invalid or expired. Check backend GITHUB_TOKEN.")

        if status in (403, 429):
            body_msg = ""
            try:
                body_json = response.json()
                if isinstance(body_json, dict):
                    body_msg = str(body_json.get("message") or "")
            except Exception:
                body_msg = ""

            low_msg = body_msg.lower()
            is_primary_limit = meta["remaining"] == 0 or "api rate limit exceeded" in low_msg
            is_secondary_limit = (
                status == 429
                or meta["retry_after"] is not None
                or "secondary rate limit" in low_msg
                or "abuse detection" in low_msg
            )
            if is_primary_limit or is_secondary_limit:
                msg = _format_rate_limit_message(
                    remaining=meta["remaining"],
                    limit=meta["limit"],
                    reset_ts=meta["reset"],
                    retry_after=meta["retry_after"],
                    is_secondary=is_secondary_limit and not is_primary_limit,
                )
                raise GitHubRateLimitError(
                    msg,
                    remaining=meta["remaining"],
                    limit=meta["limit"],
                    reset_timestamp=meta["reset"],
                    retry_after=meta["retry_after"],
                    is_secondary=is_secondary_limit and not is_primary_limit,
                )
            detail = f"GitHub denied access to this resource ({body_msg})." if body_msg else "GitHub denied access to this resource."
            raise GitHubForbiddenError(detail)

        if status == 409:
            raise GitHubAPIError("This repository appears to be empty (no commits or Git tree yet).", status_code=409)

        if status >= 500:
            raise GitHubNetworkError(f"GitHub is temporarily unavailable (HTTP {status}). Please try again shortly.")

        if status == 202:
            return ([] if not raw else b""), meta

        if status not in (200, 204):
            raise GitHubAPIError(f"GitHub returned an unexpected response (HTTP {status}).", status_code=status)

        if raw:
            return response.content, meta
        if status == 204 or not response.content:
            return {}, meta
        return response.json(), meta

    async def get(self, path: str, params: dict | None = None, raw: bool = False, use_cache: bool = True):
        data, _ = await self.get_with_meta(path, params=params, raw=raw, use_cache=use_cache)
        return data


async def fetch_public_repository(owner: str, name: str):
    return await GitHubClient().get(f"repos/{owner}/{name}")


def _extract_readme_summary(readme_text: str | None) -> str | None:
    if not readme_text:
        return None
    cleaned_lines = []
    in_code_block = False
    for raw_line in readme_text.splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block or not line:
            continue
        if (
            line.startswith("#")
            or line.startswith("!")
            or line.startswith("[![")
            or line.startswith("<")
            or set(line) <= {"-", "=", "*", "_"}
        ):
            continue
        plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        plain = re.sub(r"[`*_~]+", "", plain).strip()
        if plain:
            cleaned_lines.append(plain)
        if len(cleaned_lines) >= 4:
            break
    if not cleaned_lines:
        return "README is present but contains no introductory prose."
    summary = " ".join(cleaned_lines)
    return summary[:600].rstrip() + ("…" if len(summary) > 600 else "")


async def fetch_analysis(
    owner: str,
    name: str,
    page: int = 1,
    per_page: int = 30,
    commit_query: str | None = None,
    author: str | None = None,
    since: str | None = None,
    until: str | None = None,
    sort: str = "newest",
):
    gh = GitHubClient()
    repo = await gh.get(f"repos/{owner}/{name}")
    branch = repo.get("default_branch") or "main"

    commits_params: dict = {"per_page": min(max(per_page, 1), 100), "page": max(page, 1)}
    if author:
        commits_params["author"] = author
    if since:
        commits_params["since"] = since
    if until:
        commits_params["until"] = until

    async def safe_tree():
        try:
            return await gh.get(f"repos/{owner}/{name}/git/trees/{branch}", {"recursive": "1"})
        except GitHubAPIError as exc:
            if exc.status_code == 409:
                return {"tree": [], "truncated": False}
            raise

    async def safe_languages():
        try:
            res = await gh.get(f"repos/{owner}/{name}/languages")
            return res if isinstance(res, dict) else {}
        except GitHubNotFoundError:
            return {}

    async def safe_commits():
        try:
            return await gh.get_with_meta(f"repos/{owner}/{name}/commits", commits_params)
        except GitHubAPIError as exc:
            if exc.status_code == 409:
                return [], {}
            raise

    async def safe_contributors():
        try:
            res = await gh.get(f"repos/{owner}/{name}/contributors", {"per_page": 100, "page": 1})
            return res if isinstance(res, list) else []
        except (GitHubNotFoundError, GitHubAPIError):
            return []

    async def safe_contributor_stats():
        rem = get_rate_limit_state().get("remaining")
        if rem is not None and rem < 10:
            return []
        try:
            res = await gh.get(f"repos/{owner}/{name}/stats/contributors")
            return res if isinstance(res, list) else []
        except GitHubRateLimitError:
            raise
        except Exception:
            return []

    async def safe_readme():
        try:
            blob = await gh.get(f"repos/{owner}/{name}/readme")
            if isinstance(blob, dict) and blob.get("content"):
                return base64.b64decode(blob.get("content", "")).decode("utf-8", errors="replace")[:12000]
            return None
        except GitHubNotFoundError:
            return None
        except GitHubRateLimitError:
            raise
        except Exception:
            return None

    tree_data, languages, (commits, commits_meta), contributors, contributor_stats, readme = await asyncio.gather(
        safe_tree(),
        safe_languages(),
        safe_commits(),
        safe_contributors(),
        safe_contributor_stats(),
        safe_readme(),
    )

    if not isinstance(commits, list):
        commits = []

    tree = tree_data.get("tree", []) if isinstance(tree_data, dict) else []
    truncated = bool(tree_data.get("truncated")) if isinstance(tree_data, dict) else False
    files = [x for x in tree if x.get("type") == "blob"]
    dirs = [x for x in tree if x.get("type") == "tree"]

    raw_commit_count = len(commits)
    link_has_next = commits_meta.get("link_has_next") if isinstance(commits_meta, dict) else None
    has_more = link_has_next if link_has_next is not None else (raw_commit_count >= per_page)

    if commit_query:
        q = commit_query.lower()
        commits = [
            c
            for c in commits
            if q
            in (
                c.get("commit", {}).get("message", "")
                + " "
                + c.get("sha", "")
                + " "
                + c.get("commit", {}).get("author", {}).get("name", "")
            ).lower()
        ]
    if sort == "oldest":
        commits = list(reversed(commits))

    ext_counts: dict[str, int] = {}
    dir_counts: dict[str, int] = {}
    largest: list[dict] = []
    for item in files:
        path = item.get("path", "")
        fname = path.rsplit("/", 1)[-1]
        ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else "(no extension)"
        ext_counts[ext] = ext_counts.get(ext, 0) + 1
        parent = path.rsplit("/", 1)[0] if "/" in path else "/"
        dir_counts[parent] = dir_counts.get(parent, 0) + 1
        largest.append({"path": path, "size": item.get("size", 0)})
    largest.sort(key=lambda x: x["size"], reverse=True)

    commits_out = []
    for c in commits:
        ca = c.get("commit", {}).get("author", {}) or {}
        gh_author = c.get("author") or {}
        commits_out.append(
            {
                "sha": c.get("sha", ""),
                "short_sha": (c.get("sha", "") or "")[:7],
                "message": (c.get("commit", {}).get("message", "") or "").splitlines()[0]
                if c.get("commit", {}).get("message")
                else "",
                "author": ca.get("name") or gh_author.get("login") or "Unknown",
                "username": gh_author.get("login"),
                "avatar": gh_author.get("avatar_url"),
                "date": ca.get("date"),
                "url": c.get("html_url"),
            }
        )

    contrib_out = []
    stats_by_login = {}
    for item in contributor_stats:
        login = (item.get("author") or {}).get("login")
        weeks = item.get("weeks") or []
        if login:
            active = [w for w in weeks if (w.get("c", 0) or w.get("a", 0) or w.get("d", 0))]
            stats_by_login[login] = {
                "additions": sum(w.get("a", 0) for w in weeks),
                "deletions": sum(w.get("d", 0) for w in weeks),
                "first_contribution": min((w.get("w") for w in active), default=None),
                "last_contribution": max((w.get("w") for w in active), default=None),
            }
    for c in contributors:
        extra = stats_by_login.get(c.get("login"), {})
        contrib_out.append(
            {
                "username": c.get("login"),
                "avatar": c.get("avatar_url"),
                "commits": c.get("contributions", 0),
                "url": c.get("html_url"),
                "type": c.get("type"),
                **extra,
            }
        )

    readme_summary = _extract_readme_summary(readme)

    return {
        "repository": {
            "owner": repo.get("owner", {}).get("login", owner),
            "name": repo.get("name", name),
            "full_name": repo.get("full_name", f"{owner}/{name}"),
            "description": repo.get("description"),
            "html_url": repo.get("html_url"),
            "language": repo.get("language"),
            "default_branch": branch,
            "visibility": repo.get("visibility") or "public",
            "private": repo.get("private", False),
            "stars": repo.get("stargazers_count", 0),
            "forks": repo.get("forks_count", 0),
            "watchers": repo.get("subscribers_count", 0),
            "open_issues": repo.get("open_issues_count", 0),
            "created_at": repo.get("created_at"),
            "updated_at": repo.get("updated_at"),
            "pushed_at": repo.get("pushed_at"),
        },
        "metrics": {
            "file_count": len(files),
            "directory_count": len(dirs),
            "tree_truncated": truncated,
            "languages": languages,
            "file_types": ext_counts,
            "directories": dir_counts,
            "largest_files": largest[:10],
            "readme_summary": readme_summary,
            "readme_available": bool(readme),
        },
        "tree": {
            "entries": [
                {"path": x.get("path"), "type": x.get("type"), "size": x.get("size"), "sha": x.get("sha")}
                for x in tree[:20000]
            ],
            "truncated": truncated,
        },
        "commits": {"items": commits_out, "page": page, "per_page": per_page, "has_more": has_more},
        "contributors": {
            "items": contrib_out,
            "note": "GitHub contributor statistics; may be incomplete for very large repositories or anonymous contributors.",
        },
        "rate_limit": get_rate_limit_state(),
    }


async def fetch_commit_detail(owner: str, name: str, sha: str):
    return await GitHubClient().get(f"repos/{owner}/{name}/commits/{sha}")
