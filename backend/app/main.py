import asyncio
import base64
import json
import time

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from starlette.middleware.base import BaseHTTPMiddleware

from .advanced_analytics import compare_repositories, explain_repository
from .api_schemas import (
    ExplainerRequest,
    RepositoryComparisonRequest,
    RepositoryValidationRequest,
    RepositoryValidationResponse,
)
from .config import settings
from .github_client import (
    GitHubAPIError,
    GitHubAuthError,
    GitHubClient,
    GitHubForbiddenError,
    GitHubNetworkError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    InvalidRepositoryURL,
    fetch_analysis,
    fetch_commit_detail,
    fetch_public_repository,
    get_rate_limit_state,
    invalidate_repo_cache,
    normalize_github_url,
)
from .repository_history import (
    compare_file_revisions,
    compare_snapshots,
    get_file_history,
    get_file_revision,
    get_forks,
    get_refs,
    get_snapshot,
    resolve_snapshot_date,
)
from .repository_insights import (
    GRAPH_MAX_FILES,
    build_architecture_graph,
    health_report,
    parse_relationships,
    select_priority_source_files,
)
from .repository_management import (
    build_export,
    csv_bytes,
    pdf_bytes,
    store as phase6_store,
)

app = FastAPI(
    title="RepoTrace API",
    version="1.0.0",
    description="Read-only GitHub repository intelligence API for RepoTrace.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type"],
    expose_headers=["Content-Disposition"],
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cache-Control", "no-store" if request.url.path.startswith("/api/") else "no-cache")
        return response


app.add_middleware(SecurityHeadersMiddleware)

_PHASE4_CACHE: dict[str, dict] = {}
_GRAPH_CACHE: dict[str, dict] = {}


def _clear_derived_repo_caches(owner: str, name: str) -> None:
    key_prefix = f"{owner.lower()}/{name.lower()}"
    for cache in (_PHASE4_CACHE, _GRAPH_CACHE):
        for k in list(cache.keys()):
            if k.lower() == key_prefix or k.lower().startswith(key_prefix + ":"):
                cache.pop(k, None)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "service": "repotrace-api",
        "phase": 7,
        "read_only": True,
        "rate_limit": get_rate_limit_state(),
    }


@app.get("/api/rate-limit")
async def rate_limit_status():
    return {"rate_limit": get_rate_limit_state(), "authenticated": bool(settings.github_token)}


async def translate_errors(call):
    try:
        return await call
    except GitHubRateLimitError as exc:
        headers = {}
        if exc.retry_after:
            headers["Retry-After"] = str(exc.retry_after)
        raise HTTPException(status_code=429, detail=str(exc), headers=headers) from exc
    except (GitHubNotFoundError, LookupError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except GitHubAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (GitHubForbiddenError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except GitHubAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except (GitHubNetworkError, ConnectionError, httpx.TimeoutException, httpx.RequestError) as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc) if isinstance(exc, GitHubNetworkError) else "Could not reach GitHub. Check your connection and try again.",
        ) from exc
    except RuntimeError as exc:
        status = 429 if "rate limit" in str(exc).lower() else 502
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@app.post("/api/repositories/validate", response_model=RepositoryValidationResponse)
async def validate_repository(payload: RepositoryValidationRequest):
    try:
        parsed = normalize_github_url(payload.url)
    except InvalidRepositoryURL as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    repo = await translate_errors(fetch_public_repository(parsed.owner, parsed.name))
    if repo.get("private", False):
        raise HTTPException(
            status_code=403,
            detail="Private repositories are not supported yet. Authenticated access will be added separately.",
        )
    return RepositoryValidationResponse(
        valid=True,
        owner=repo.get("owner", {}).get("login", parsed.owner),
        name=repo.get("name", parsed.name),
        canonical_url=parsed.canonical_url,
        full_name=repo.get("full_name", f"{parsed.owner}/{parsed.name}"),
        description=repo.get("description"),
        default_branch=repo.get("default_branch"),
        visibility=repo.get("visibility") or "public",
        private=False,
        stars=repo.get("stargazers_count", 0),
        forks=repo.get("forks_count", 0),
        watchers=repo.get("subscribers_count", 0),
        open_issues=repo.get("open_issues_count", 0),
        language=repo.get("language"),
        html_url=repo.get("html_url", parsed.canonical_url),
        created_at=repo.get("created_at"),
        updated_at=repo.get("updated_at"),
        message="Repository verified successfully. Ready for analysis.",
    )


@app.get("/api/repositories/{owner}/{name}/analysis")
async def repository_analysis(
    owner: str,
    name: str,
    page: int = Query(1, ge=1),
    per_page: int = Query(30, ge=1, le=100),
    q: str | None = None,
    author: str | None = None,
    since: str | None = None,
    until: str | None = None,
    sort: str = Query("newest", pattern="^(newest|oldest)$"),
    refresh: bool = Query(False),
):
    if refresh:
        invalidate_repo_cache(owner, name)
        _clear_derived_repo_caches(owner, name)
    return await translate_errors(fetch_analysis(owner, name, page, per_page, q, author, since, until, sort))


@app.get("/api/repositories/{owner}/{name}/commits/{sha}")
async def commit_detail(owner: str, name: str, sha: str):
    data = await translate_errors(fetch_commit_detail(owner, name, sha))
    c = data.get("commit", {})
    return {
        "sha": data.get("sha"),
        "message": c.get("message"),
        "author": c.get("author"),
        "committer": c.get("committer"),
        "stats": data.get("stats", {}),
        "files": [
            {
                "filename": f.get("filename"),
                "status": f.get("status"),
                "additions": f.get("additions"),
                "deletions": f.get("deletions"),
                "changes": f.get("changes"),
                "patch": f.get("patch"),
                "blob_url": f.get("blob_url"),
            }
            for f in data.get("files", [])
        ],
        "html_url": data.get("html_url"),
    }


@app.get("/api/repositories/{owner}/{name}/files/history")
async def file_history(
    owner: str,
    name: str,
    path: str = Query(..., min_length=1),
    page: int = Query(1, ge=1),
    per_page: int = Query(30, ge=1, le=100),
):
    return await translate_errors(get_file_history(owner, name, path, page, per_page))


@app.get("/api/repositories/{owner}/{name}/files/content")
async def file_revision(
    owner: str,
    name: str,
    path: str = Query(..., min_length=1),
    ref: str = Query(..., min_length=1),
):
    return await translate_errors(get_file_revision(owner, name, path, ref))


@app.get("/api/repositories/{owner}/{name}/fork-divergence")
async def fork_divergence(
    owner: str,
    name: str,
    page: int = Query(1, ge=1),
    per_page: int = Query(30, ge=1, le=100),
):
    return await translate_errors(get_forks(owner, name, page, per_page))


@app.get("/api/repositories/{owner}/{name}/refs")
async def repository_refs(owner: str, name: str):
    return await translate_errors(get_refs(owner, name))


@app.get("/api/repositories/{owner}/{name}/snapshots/{ref:path}")
async def repository_snapshot(owner: str, name: str, ref: str):
    return await translate_errors(get_snapshot(owner, name, ref))


@app.get("/api/repositories/{owner}/{name}/snapshot-compare")
async def repository_snapshot_compare(
    owner: str,
    name: str,
    base: str = Query(..., min_length=1),
    head: str = Query(..., min_length=1),
):
    return await translate_errors(compare_snapshots(owner, name, base, head))


@app.get("/api/repositories/{owner}/{name}/snapshot-by-date")
async def repository_snapshot_by_date(
    owner: str,
    name: str,
    date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
):
    return await translate_errors(resolve_snapshot_date(owner, name, date))


@app.get("/api/repositories/{owner}/{name}/files/compare")
async def file_revision_compare(
    owner: str,
    name: str,
    path: str = Query(..., min_length=1),
    base: str = Query(..., min_length=1),
    head: str = Query(..., min_length=1),
):
    return await translate_errors(compare_file_revisions(owner, name, path, base, head))


async def phase4_evidence(owner: str, name: str):
    gh = GitHubClient()
    key = f"{owner.lower()}/{name.lower()}"
    now = time.time()
    if key in _PHASE4_CACHE and now - _PHASE4_CACHE[key]["time"] < 300:
        return _PHASE4_CACHE[key]["data"]
    repo = await gh.get(f"repos/{owner}/{name}")
    branch = repo.get("default_branch") or "main"
    try:
        tree = await gh.get(f"repos/{owner}/{name}/git/trees/{branch}", {"recursive": "1"})
    except GitHubAPIError as exc:
        if exc.status_code == 409:
            tree = {"tree": [], "truncated": False}
        else:
            raise
    entries = tree.get("tree", []) if isinstance(tree, dict) else []
    files = [x for x in entries if x.get("type") == "blob"]
    evidence = {"files": files, "open_issues": repo.get("open_issues_count")}
    try:
        branches = await gh.get(f"repos/{owner}/{name}/branches", {"per_page": 100})
        evidence["branch_count"] = len(branches) if isinstance(branches, list) else None
    except GitHubRateLimitError:
        raise
    except Exception:
        evidence["branch_count"] = None
    try:
        rem = get_rate_limit_state().get("remaining")
        if rem is not None and rem < 8:
            evidence["open_prs"] = None
        else:
            prs = await gh.get("search/issues", {"q": f"repo:{owner}/{name} is:pr is:open", "per_page": 1})
            evidence["open_prs"] = prs.get("total_count") if isinstance(prs, dict) else None
    except GitHubRateLimitError:
        evidence["open_prs"] = None
    except Exception:
        evidence["open_prs"] = None
    data = {"repo": repo, "tree": tree, "evidence": evidence}
    if len(_PHASE4_CACHE) >= 128:
        oldest = min(_PHASE4_CACHE, key=lambda k: _PHASE4_CACHE[k]["time"])
        _PHASE4_CACHE.pop(oldest, None)
    _PHASE4_CACHE[key] = {"time": now, "data": data}
    return data


@app.get("/api/repositories/{owner}/{name}/health")
async def repository_health(owner: str, name: str):
    d = await translate_errors(phase4_evidence(owner, name))
    a = await translate_errors(fetch_analysis(owner, name, 1, 100))
    return health_report(d["repo"], a.get("metrics", {}), a.get("commits", {}), a.get("contributors", {}), d["evidence"])


async def _build_repository_graph_payload(
    owner: str,
    name: str,
    limit: int = 40,
    language: str | None = None,
    refresh: bool = False,
):
    cache_key = f"{owner.lower()}/{name.lower()}:{limit}:{language or 'all'}"
    if not refresh:
        cached = _GRAPH_CACHE.get(cache_key)
        if cached and time.time() - cached["time"] < 300:
            return cached["data"]

    gh = GitHubClient()
    repo = await gh.get(f"repos/{owner}/{name}")
    branch = repo.get("default_branch") or "main"
    try:
        tree_data = await gh.get(f"repos/{owner}/{name}/git/trees/{branch}", {"recursive": "1"})
    except GitHubAPIError as exc:
        if exc.status_code == 409:
            tree_data = {"tree": [], "truncated": False}
        else:
            raise
    try:
        languages = await gh.get(f"repos/{owner}/{name}/languages")
        if not isinstance(languages, dict):
            languages = {}
    except Exception:
        languages = {}

    entries = tree_data.get("tree", []) if isinstance(tree_data, dict) else []
    blobs = [x for x in entries if x.get("type") == "blob"]

    # Dynamically cap blob fetches to avoid exhausting GitHub API rate limits.
    rl = get_rate_limit_state()
    rem = rl.get("remaining")
    if settings.github_token:
        budget_cap = min(limit, 80)
        if rem is not None:
            budget_cap = min(budget_cap, max(0, rem - 30))
    else:
        budget_cap = min(limit, 18)
        if rem is not None:
            budget_cap = min(budget_cap, max(0, rem - 10))

    candidates_all = select_priority_source_files(blobs, len(blobs))
    selected = candidates_all[:budget_cap]

    sem = asyncio.Semaphore(8)
    rate_limited_during_blobs = False

    async def load(item):
        nonlocal rate_limited_during_blobs
        if rate_limited_during_blobs:
            return {"path": item["path"], "content": ""}
        async with sem:
            if rate_limited_during_blobs:
                return {"path": item["path"], "content": ""}
            try:
                blob = await gh.get(f"repos/{owner}/{name}/git/blobs/{item['sha']}")
                raw = base64.b64decode(blob.get("content", ""))
                if len(raw) > 500_000:
                    return {"path": item["path"], "content": ""}
                return {"path": item["path"], "content": raw.decode("utf-8", errors="replace")}
            except GitHubRateLimitError:
                rate_limited_during_blobs = True
                return {"path": item["path"], "content": ""}
            except Exception:
                return {"path": item["path"], "content": ""}

    files = await asyncio.gather(*(load(x) for x in selected)) if selected else []
    result = parse_relationships(files)

    if language:
        result["nodes"] = [n for n in result["nodes"] if n["language"] == language]
        ids = {n["id"] for n in result["nodes"]}
        result["edges"] = [e for e in result["edges"] if e["source"] in ids and e["target"] in ids]

    result["architecture"] = build_architecture_graph(repo, entries, result, languages)
    result["stats"].update(
        {
            "candidate_source_files": len(candidates_all),
            "requested_limit": limit,
            "effective_blob_budget": budget_cap,
            "tree_truncated": bool(tree_data.get("truncated")) if isinstance(tree_data, dict) else False,
            "files_omitted_by_limit": max(0, len(candidates_all) - len(selected)),
            "rate_limit_capped": rate_limited_during_blobs or budget_cap < min(limit, len(candidates_all)),
        }
    )
    result["cache_seconds"] = 300
    result["rate_limit"] = get_rate_limit_state()

    if len(_GRAPH_CACHE) >= 64:
        oldest = min(_GRAPH_CACHE, key=lambda k: _GRAPH_CACHE[k]["time"])
        _GRAPH_CACHE.pop(oldest, None)
    _GRAPH_CACHE[cache_key] = {"time": time.time(), "data": result}
    return result


@app.get("/api/repositories/{owner}/{name}/graph")
async def repository_graph(
    owner: str,
    name: str,
    limit: int = Query(40, ge=1, le=500),
    language: str | None = None,
    refresh: bool = Query(False),
):
    if refresh:
        _clear_derived_repo_caches(owner, name)
    return await translate_errors(_build_repository_graph_payload(owner, name, limit, language, refresh))


# Backend compatibility endpoints (removed from user-facing UI per Issue 5)
@app.post("/api/repositories/compare")
async def compare_repository_pair(payload: RepositoryComparisonRequest):
    try:
        a = normalize_github_url(payload.repository_a)
        b = normalize_github_url(payload.repository_b)
    except InvalidRepositoryURL as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    ra, rb = await asyncio.gather(
        fetch_public_repository(a.owner, a.name),
        fetch_public_repository(b.owner, b.name),
        return_exceptions=True,
    )
    for result in (ra, rb):
        if isinstance(result, GitHubRateLimitError):
            raise HTTPException(status_code=429, detail=str(result))
        if isinstance(result, (GitHubNotFoundError, LookupError)):
            raise HTTPException(status_code=404, detail=str(result))
        if isinstance(result, (GitHubAuthError, GitHubForbiddenError, PermissionError)):
            raise HTTPException(status_code=403, detail=str(result))
        if isinstance(result, Exception):
            raise HTTPException(
                status_code=503,
                detail="Could not validate both repositories. Check GitHub availability and rate limits.",
            )
        if result.get("private"):
            raise HTTPException(status_code=403, detail="Private repositories are not supported.")
    return await translate_errors(compare_repositories(a, b))


@app.post("/api/repositories/{owner}/{name}/explain")
async def repository_explainer(owner: str, name: str, payload: ExplainerRequest):
    repo = await translate_errors(fetch_public_repository(owner, name))
    if repo.get("private"):
        raise HTTPException(status_code=403, detail="Private repositories are not supported.")
    try:
        return await explain_repository(owner, name, payload.question)
    except RuntimeError as exc:
        raise HTTPException(status_code=429 if "rate limit" in str(exc).lower() else 502, detail=str(exc)) from exc
    except (httpx.TimeoutException, httpx.RequestError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve repository evidence or contact the AI provider.",
        ) from exc


async def _gather_export_inputs(owner: str, name: str):
    analysis = await translate_errors(fetch_analysis(owner, name, 1, 100))
    graph = None
    try:
        graph = await _build_repository_graph_payload(owner, name, limit=25, language=None, refresh=False)
    except GitHubRateLimitError:
        # Build tree-only architecture graph from already-fetched analysis without failing export
        repo = analysis.get("repository", {})
        entries = analysis.get("tree", {}).get("entries", [])
        langs = analysis.get("metrics", {}).get("languages", {})
        empty_parsed = parse_relationships([])
        graph = {
            **empty_parsed,
            "architecture": build_architecture_graph(repo, entries, empty_parsed, langs),
        }
    except Exception:
        repo = analysis.get("repository", {})
        entries = analysis.get("tree", {}).get("entries", [])
        langs = analysis.get("metrics", {}).get("languages", {})
        empty_parsed = parse_relationships([])
        graph = {
            **empty_parsed,
            "architecture": build_architecture_graph(repo, entries, empty_parsed, langs),
        }
    return analysis, graph


@app.get("/api/repositories/{owner}/{name}/export/json")
async def export_repository_json(owner: str, name: str, include_optional: bool = True):
    analysis, graph = await _gather_export_inputs(owner, name)
    report = build_export(owner, name, analysis, graph=graph if include_optional else None)
    safe_owner = owner.replace('"', "")
    safe_name = name.replace('"', "")
    return Response(
        content=json.dumps(report, ensure_ascii=False, indent=2, default=str),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{safe_owner}-{safe_name}-repotrace-report.json"'},
    )


@app.get("/api/repositories/{owner}/{name}/export/csv")
async def export_repository_csv(
    owner: str,
    name: str,
    dataset: str = Query("report"),
    path: str | None = None,
    other_repository: str | None = None,
):
    analysis, graph = await _gather_export_inputs(owner, name)
    extra = {"graph": graph, "report": build_export(owner, name, analysis, graph=graph)}
    if dataset == "file_history":
        if not path:
            raise HTTPException(status_code=422, detail="path is required for file_history CSV.")
        extra = await translate_errors(get_file_history(owner, name, path, 1, 100))
    elif dataset == "comparison":
        if not other_repository:
            raise HTTPException(status_code=422, detail="other_repository is required for comparison CSV.")
        try:
            a = normalize_github_url(f"https://github.com/{owner}/{name}")
            b = normalize_github_url(other_repository)
        except InvalidRepositoryURL as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        extra = {"comparison": await translate_errors(compare_repositories(a, b))}
    try:
        data = csv_bytes(dataset, analysis, extra)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    safe_owner = owner.replace('"', "")
    safe_name = name.replace('"', "")
    suffix = "repotrace-report" if dataset == "report" else dataset
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_owner}-{safe_name}-{suffix}.csv"'},
    )


@app.get("/api/repositories/{owner}/{name}/export/pdf")
async def export_repository_pdf(owner: str, name: str):
    analysis, graph = await _gather_export_inputs(owner, name)
    report = build_export(owner, name, analysis, graph=graph)
    try:
        data = pdf_bytes(report)
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"PDF report generation failed: {exc}") from exc
    safe_owner = owner.replace('"', "")
    safe_name = name.replace('"', "")
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_owner}-{safe_name}-repotrace-report.pdf"'},
    )


@app.get("/api/saved-repositories")
async def saved_repositories():
    return {"items": phase6_store.list_repositories()}


@app.post("/api/saved-repositories/{owner}/{name}")
async def save_repository(owner: str, name: str):
    repo = await translate_errors(fetch_public_repository(owner, name))
    if repo.get("private"):
        raise HTTPException(status_code=403, detail="Private repositories are not supported.")
    item = phase6_store.save_repository(
        owner,
        name,
        {
            "description": repo.get("description"),
            "default_branch": repo.get("default_branch"),
            "stars": repo.get("stargazers_count"),
            "html_url": repo.get("html_url"),
            "language": repo.get("language"),
            "created_at": repo.get("created_at"),
            "updated_at": repo.get("updated_at"),
        },
    )
    return item


@app.delete("/api/saved-repositories/{owner}/{name}")
async def delete_saved_repository(owner: str, name: str):
    if not phase6_store.remove_repository(owner, name):
        raise HTTPException(status_code=404, detail="Saved repository not found.")
    return {"deleted": True, "full_name": f"{owner}/{name}"}


@app.get("/api/saved-repositories/{owner}/{name}/history")
async def saved_repository_history(owner: str, name: str):
    return {"items": phase6_store.history(owner, name)}


@app.post("/api/saved-repositories/{owner}/{name}/reanalyze")
async def reanalyze_saved_repository(owner: str, name: str):
    invalidate_repo_cache(owner, name)
    _clear_derived_repo_caches(owner, name)
    phase6_store.update_status(owner, name, "running")
    phase6_store.add_history(owner, name, "running")
    try:
        result = await translate_errors(fetch_analysis(owner, name, 1, 100))
        phase6_store.update_status(owner, name, "complete")
        phase6_store.add_history(
            owner,
            name,
            "complete",
            {"commit_count": len(result.get("commits", {}).get("items", []))},
        )
        saved = next(
            (x for x in phase6_store.list_repositories() if x.get("full_name", "").lower() == f"{owner}/{name}".lower()),
            {},
        )
        return {
            "status": "complete",
            "repository": result.get("repository"),
            "last_analyzed_at": saved.get("last_analyzed_at"),
        }
    except Exception as exc:
        phase6_store.update_status(owner, name, "failed", str(exc))
        phase6_store.add_history(owner, name, "failed", {"error": str(exc)[:500]})
        raise


@app.get("/api/settings")
async def get_phase6_settings():
    return {"settings": phase6_store.get_settings()}


@app.put("/api/settings")
async def put_phase6_settings(payload: dict):
    allowed = {"theme", "default_dashboard", "analysis_per_page", "export_format", "include_ai_explanations"}
    if any(k not in allowed for k in payload):
        raise HTTPException(status_code=422, detail="Unsupported setting.")
    if "theme" in payload and payload["theme"] not in {"system", "light", "dark"}:
        raise HTTPException(status_code=422, detail="theme must be system, light or dark.")
    if "analysis_per_page" in payload and (
        not isinstance(payload["analysis_per_page"], int) or not 1 <= payload["analysis_per_page"] <= 100
    ):
        raise HTTPException(status_code=422, detail="analysis_per_page must be between 1 and 100.")
    if "export_format" in payload and payload["export_format"] not in {"pdf", "csv", "json"}:
        raise HTTPException(status_code=422, detail="Unsupported export format.")
    if "default_dashboard" in payload and payload["default_dashboard"] not in {"overview", "commits", "contributors", "dna"}:
        raise HTTPException(status_code=422, detail="Unsupported default dashboard.")
    if "include_ai_explanations" in payload and not isinstance(payload["include_ai_explanations"], bool):
        raise HTTPException(status_code=422, detail="include_ai_explanations must be boolean.")
    return {"settings": phase6_store.put_settings(payload)}
