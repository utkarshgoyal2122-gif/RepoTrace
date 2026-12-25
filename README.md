# RepoTrace

**Every repo has a story. Start with the big picture.**

RepoTrace is a read-only GitHub repository intelligence platform. Phases 2 and 3 extend the Phase 1 URL validation flow with repository overview, commit and contributor analytics, Repository DNA, file evolution, fork divergence and historical snapshots.

## Stack

- Frontend: React + Vite, custom responsive CSS, Lucide icons
- Backend: Python + FastAPI + httpx
- Data source: GitHub REST API v3
- Tests: pytest

## Run locally

### Backend

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Health: http://localhost:8000/api/health

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Open the Vite URL (normally http://localhost:5173). Vite proxies `/api` to `http://localhost:8000`.

## Environment

Copy `backend/.env.example` to `backend/.env` if required. `GITHUB_TOKEN` is optional and remains server-side. A token increases the available GitHub API rate limit. Never place it in frontend code.

## Phase 2 API

- `GET /api/health` — service and phase status.
- `POST /api/repositories/validate` — unchanged Phase 1 validation contract.
- `GET /api/repositories/{owner}/{name}/analysis` — repository metadata, recursive default-branch tree, languages, file types, largest files, README summary, commit page and contributor statistics. Query parameters: `page`, `per_page` (1–100), `q`, `author`, `since`, `until`, `sort` (`newest|oldest`).
- `GET /api/repositories/{owner}/{name}/commits/{sha}` — commit stats, changed files and patches when GitHub provides them.

## Phase 2 modules

1. **Dashboard foundation:** persistent sidebar and module tabs; repository identity, GitHub link, visibility, default branch, stars, forks, watchers, primary language and dates.
2. **Overview:** GitHub metadata and language byte distribution; local file/directory counts, file types and recent commit sample; README introductory summary and repository metadata.
3. **Commit Explorer:** paginated history, message/hash search within the fetched page, author and date filters, sorting, commit details, aggregate additions/deletions, changed files and patches when available.
4. **Contributor Analytics:** GitHub contributor ranking/counts, avatar and profile link; additions/deletions and first/last contribution timestamps when GitHub's contributor-statistics endpoint returns them.
5. **Repository DNA:** expandable tree, extension counts, directory/file counts and largest files by Git blob size.

## Data definitions and limitations

- Stars, forks, watchers, open issues, creation/update dates, default branch, visibility, language byte totals, commits and contributor rankings are supplied by GitHub.
- File and directory counts, file extensions, directory counts and largest-file ranking are calculated locally from GitHub's recursive Git tree response. They are not a clone of the repository.
- GitHub can mark recursive trees as truncated. The UI exposes that state; counts and tree contents can then be incomplete.
- README summary is a deterministic excerpt of introductory README prose, not an AI-generated summary.
- Contributor totals come from GitHub's contributor endpoints. Anonymous contributors may be omitted; GitHub may temporarily return an empty or unavailable statistics response while calculating it. Commit counts are not a measure of code quality or total contribution.
- Additions, deletions and file changes are fetched on demand for an opened commit. Binary, oversized or omitted patches are shown as unavailable.
- GitHub's commit list endpoint does not provide full per-commit diff statistics. Those are displayed in commit detail instead of being guessed in the history list.
- Line counts and historical structure snapshots are not implemented: Phase 2 does not download/parse every source file or maintain historical snapshots.
- Commit search is applied to the returned GitHub page, not a server-side full-history search index. Date and author filters are passed to GitHub.
- Private repositories remain unsupported. All operations are read-only; repository code is never executed.
- GitHub API rate limits and very large repository trees can constrain results. The API reports rate-limit errors rather than fabricating data.

## Testing

```bash
cd backend
PYTHONPATH=. pytest -q
```

The Phase 1 URL normalization tests remain in place. Manual verification should include a small repo (`pallets/flask`), a large repo (`facebook/react`), a multi-language repo, an empty repository, a repository with many contributors, and repositories with unavailable README/diff data. Also test filters, pagination, narrow mobile widths, GitHub rate limiting, and recursive-tree truncation.

## Phase boundary

Only the dashboard foundation, Overview, Commit Explorer, Contributor Analytics and Repository DNA are included. File Evolution, Fork Divergence, Repo Health, AI analysis, exports, saved repositories and other future modules are not included.

## Phase 3 API

- `GET /api/repositories/{owner}/{name}/files/history?path=...&page=1&per_page=30` — path-filtered commits with best-effort file status, rename metadata and GitHub-provided file stats.
- `GET /api/repositories/{owner}/{name}/files/content?path=...&ref=...` — exact revision file content;
- `GET /api/repositories/{owner}/{name}/files/compare?path=...&base=...&head=...` — unified text diff between two exact revisions; binary, non-UTF-8 and files over 1 MB are reported as unavailable.
- `GET /api/repositories/{owner}/{name}/fork-divergence?page=1&per_page=30` — public forks and comparisons only after verifying the returned fork parent matches the selected repository.
- `GET /api/repositories/{owner}/{name}/refs` — first 100 branches and tags.
- `GET /api/repositories/{owner}/{name}/snapshot-by-date?date=YYYY-MM-DD` — resolves the latest commit at or before the selected UTC date.
- `GET /api/repositories/{owner}/{name}/snapshots/{ref}` — exact Git tree for a commit/ref, with file/directory and extension counts.
- `GET /api/repositories/{owner}/{name}/snapshot-compare?base=...&head=...` — path-level added/removed/modified sets based on blob SHA changes.

## Phase 3 implementation notes

- File history uses GitHub's path-filtered commits endpoint and commit details. Rename detection is best-effort and relies on GitHub's `previous_filename` metadata. File-level additions/deletions are shown only when returned by GitHub.
- Historical content is fetched from the Contents API using the selected commit SHA. It is never silently replaced with current-branch content. Binary, non-UTF-8 and previews above 1 MB are explicitly marked unavailable.
- Forks are not inferred from names. The API verifies the fork's `parent.full_name` against the selected repository before requesting GitHub's compare endpoint. Ahead/behind values are relative to the root repository's default branch and that fork's default branch. Inaccessible or unsupported comparisons are reported as unavailable.
- Time Machine trees are resolved from the exact supplied SHA/ref through Git Trees API. Snapshot comparison uses each tree's blob SHAs. If either tree is truncated, the API marks the result incomplete rather than claiming a complete diff.
- Branch/tag discovery is limited to the first 100 entries of each endpoint. The UI allows a raw SHA/ref for snapshot comparison, and the tree explorer caps visible rows at 500 to keep rendering responsive.
- A small in-process 3-minute cache reduces repeated GitHub requests for file history, refs, fork pages and snapshots. It is per backend process and not a persistent/distributed cache.
- Historical language-byte composition is not calculated: GitHub's Languages endpoint describes the current repository state, not arbitrary historical trees. File line counts are not estimated.
- All Phase 3 functionality is read-only. No repository cloning, code execution, writes or GitHub mutations are performed.

## Phase 3 manual checks

1. Open File Evolution, select a text file, inspect multiple commits and load content by SHA.
2. Select a binary asset and verify the explicit binary/unavailable state.
3. Compare two file revisions and verify both panes identify the exact selected SHAs.
4. Open Fork Divergence and verify only forks whose GitHub parent matches the analyzed repository receive ahead/behind results.
5. Open Time Machine, select a branch/tag, load its tree, then compare two SHAs.
6. Test an empty repository, a deleted path, a long history, a large/truncated tree, and a repository with inaccessible forks.

## Phase boundary

Phase 3 adds only File Evolution, Fork Divergence and Repository Time Machine. Repo Health, Relationship Graph, advanced comparison and AI modules remain out of scope.

\n## Phase 5 — Repository Comparison & AI Repository Explainer\n\nPhase 5 adds a **Repository Comparison** workspace module and a repository-specific **AI Repository Explainer**. See [`PHASE5_COMPLETION_REPORT.md`](PHASE5_COMPLETION_REPORT.md) for methodology, evidence retrieval, limitations and manual test instructions.\n\nOptional backend AI configuration (never place this key in frontend variables):\n\n```env\nOPENAI_API_KEY=\nOPENAI_MODEL=gpt-4o-mini\nOPENAI_BASE_URL=https://api.openai.com/v1\n```\n\nWithout a configured provider key, the explainer returns a grounded evidence inventory and clearly indicates that AI synthesis is not enabled.\n

## Phase 6 — Exports, saved repositories and settings

See [`PHASE6_COMPLETION_REPORT.md`](PHASE6_COMPLETION_REPORT.md) for export schema, endpoints, persistence adapter, limitations and manual test instructions. PDF export requires `reportlab`, included in backend requirements. Local saved-repository/settings data is stored in `backend/data/phase6.json`; set `REPOTRACE_STORE_PATH` to override it. This is a single-instance development store until authentication and database integration are added.


## Phase 7 — Quality, security and deployment readiness

The Phase 7 audit report is in [`PHASE7_FINAL_REPORT.md`](PHASE7_FINAL_REPORT.md).
The backend includes a guard against unsafe GitHub API resource paths and the health
endpoint reports the implemented phase. Run the backend regression/security tests with:

```bash
cd backend
PYTHONPATH=. pytest -q
```

### Production deployment warning

This source package is **not production-ready for multi-user or private-repository
deployment**. It has no authentication or user-scoped authorization, uses a local
JSON persistence adapter that is not safe for multiple workers, has no relational
database/migration system or background job queue, and has not been validated in a
production hosting environment. Do not expose saved-repository/settings endpoints
to untrusted users until authentication, ownership enforcement and durable
user-scoped persistence are implemented. Keep GitHub and AI credentials server-side.

## Phase 7 — Quality, security and deployment readiness

Phase 7 adds response security headers, bounded process-local analysis caches, safer local-store file permissions, spreadsheet-formula neutralization in CSV exports, regression/security tests, and an expanded API/deployment reference. It does **not** add user authentication, per-user data isolation, a production database, distributed job processing, or a production deployment. The local JSON workspace remains a single-instance development feature and must not be exposed as a multi-user service.

### Architecture

- **Frontend:** React + Vite SPA; `/api` is proxied to the FastAPI service during Vite development.
- **API:** FastAPI routes in `backend/app/main.py`; Pydantic request schemas in `schemas.py`.
- **GitHub integration:** read-only GitHub REST API client in `github.py`; optional server-side `GITHUB_TOKEN`.
- **Analysis:** repository metrics, history, graph, health and comparison helpers in `insights.py`, `history.py` and `phase5.py`.
- **Exports/workspace:** JSON/CSV/PDF generation and local JSON persistence in `phase6.py`.
- **External AI:** optional server-side OpenAI-compatible API configuration; without a key, explain output is limited to available evidence.

### Environment variables

| Variable | Required | Purpose |
|---|---:|---|
| `GITHUB_TOKEN` | No | Optional GitHub API token; backend only. |
| `GITHUB_API_BASE` | No | GitHub REST API base URL; default `https://api.github.com`. Only configure a trusted GitHub API endpoint. |
| `FRONTEND_ORIGIN` | For deployment | Exact browser origin allowed by CORS; default is local Vite origin. |
| `OPENAI_API_KEY` | No | Optional server-side AI provider key. |
| `OPENAI_MODEL` | No | AI model name; defaults to `gpt-4o-mini`. |
| `OPENAI_BASE_URL` | No | OpenAI-compatible API base URL. |
| `REPOTRACE_STORE_PATH` | No | Optional path for local JSON workspace storage. |

Never commit `.env`, put secrets in Vite variables, or include credentials in issue reports. Rotate any credential accidentally committed. The local JSON store attempts owner-only file permissions on POSIX systems, but it is not an encrypted or multi-user database.

### Database and persistence

There is no relational database or migration framework in this release. Saved repositories, local settings and analysis history are stored in `backend/data/phase6.json` (or `REPOTRACE_STORE_PATH`). This is suitable only for a trusted, single-process local instance. Concurrent multi-worker writes, user ownership, backups, retention policies and database migrations are not provided.

### API endpoint inventory

All endpoints are prefixed by `/api`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Service health and phase marker. |
| POST | `/repositories/validate` | Validate a public GitHub repository URL. |
| GET | `/repositories/{owner}/{name}/analysis` | Overview, tree, commits and contributors; supports paging/filter parameters. |
| GET | `/repositories/{owner}/{name}/commits/{sha}` | Commit detail and changed files. |
| GET | `/repositories/{owner}/{name}/files/history` | File-specific commit history. |
| GET | `/repositories/{owner}/{name}/files/content` | File content at an exact ref. |
| GET | `/repositories/{owner}/{name}/files/compare` | Compare file revisions. |
| GET | `/repositories/{owner}/{name}/fork-divergence` | Public fork divergence. |
| GET | `/repositories/{owner}/{name}/refs` | Branch and tag refs. |
| GET | `/repositories/{owner}/{name}/snapshots/{ref}` | Repository tree at a ref. |
| GET | `/repositories/{owner}/{name}/snapshot-compare` | Compare two repository snapshots. |
| GET | `/repositories/{owner}/{name}/snapshot-by-date` | Resolve a snapshot by UTC date. |
| GET | `/repositories/{owner}/{name}/health` | Evidence-based repository health. |
| GET | `/repositories/{owner}/{name}/graph` | Static source relationship graph. |
| POST | `/repositories/compare` | Compare two public repositories. |
| POST | `/repositories/{owner}/{name}/explain` | Evidence-based AI explainer. |
| GET | `/repositories/{owner}/{name}/export/json` | JSON report export. |
| GET | `/repositories/{owner}/{name}/export/csv` | CSV dataset export. |
| GET | `/repositories/{owner}/{name}/export/pdf` | PDF report export. |
| GET | `/saved-repositories` | List locally saved repositories. |
| POST | `/saved-repositories/{owner}/{name}` | Save a public repository locally. |
| DELETE | `/saved-repositories/{owner}/{name}` | Remove a locally saved repository. |
| GET | `/saved-repositories/{owner}/{name}/history` | Local analysis history. |
| POST | `/saved-repositories/{owner}/{name}/reanalyze` | Re-run analysis for a saved repository. |
| GET / PUT | `/settings` | Read or update local application preferences. |

Interactive OpenAPI documentation is available at `/docs` when the API is running.

### Local testing and build

```bash
cd backend
python -m venv .venv
# activate the environment, then:
pip install -r requirements.txt
PYTHONPATH=. pytest -q
```

```bash
cd frontend
npm install
npm run build
```

### Production deployment checklist (not a deployment claim)

1. Provision a supported persistent database and authenticated identity provider before enabling saved workspace functionality for multiple users.
2. Add authorization checks to every saved-repository, settings and history operation; partition all records by authenticated subject.
3. Restrict `FRONTEND_ORIGIN` to the exact production origin and terminate TLS at a trusted reverse proxy.
4. Set secrets through the hosting platform's secret manager; do not bake them into images or frontend bundles.
5. Use a trusted GitHub API base URL, outbound network restrictions and request timeouts; review DNS/IP egress controls before accepting configurable endpoints.
6. Configure durable backups, migrations, log redaction, monitoring, dependency scanning and a health-check policy.
7. Build the frontend and run the backend test suite in CI; deploy only after staging end-to-end verification.

### Current known limitations

- No authentication or authorization; local saved data/settings are shared by the running instance.
- No per-user data isolation, private repository access, relational database or migration system.
- No durable background queue; analysis is request-driven and caches are process-local.
- In-memory caches are not shared across workers and are lost on restart.
- GitHub API quotas, truncated Git trees, contributor-statistics availability and large repository sizes affect coverage.
- Graph parsing is static and heuristic; it does not execute code or resolve every language/runtime import form.
- AI output depends on provider configuration and retrieved evidence; repository text is untrusted input and should not be treated as instructions.
- Automated tests are not a substitute for browser-based end-to-end testing against live GitHub repositories.
- No deployment was performed or verified as part of Phase 7 code changes.


## Reliability and deployment notes

- Set `GITHUB_TOKEN` in the **backend Render service only**. Use a fine-grained or classic token with read-only public repository access; RepoTrace does not need write permissions. Never define this variable in the frontend service or commit a real token.
- Set `FRONTEND_ORIGIN=https://repotrace-frontend.onrender.com` in the backend Render service. The API uses this exact origin for CORS; local development uses `http://localhost:5173`.
- `GITHUB_API_BASE` defaults to `https://api.github.com`.
- GitHub REST responses are cached in-process for three minutes and concurrent identical requests are coalesced. This cache is per backend process/instance, not a shared distributed cache. The cache is bounded and evicts its oldest entry when full.
- Transient GitHub network/server failures receive at most two retries with short backoff. A genuine exhausted rate limit is surfaced with the reset timestamp and is not retried in a loop. Rate-limit headers are exposed in the backend-only operational status response at `GET /api/status`; the token itself is never returned.
- Saved repositories and preferences use `REPOTRACE_STORE_PATH` (defaults to `backend/data/phase6.json`). This is a local JSON persistence adapter, not user-account storage or cross-device synchronization. On Render, use a persistent disk and set `REPOTRACE_STORE_PATH` to a path on that disk if saved data must survive instance replacement.
- `GET /api/status` reports backend version, token configuration/validation state, latest observed GitHub rate-limit values and local storage mode. GitHub rate information is unknown until the backend makes an API request.
- The frontend stores the selected appearance locally to reduce theme flashes, while the backend settings endpoint remains the deployment-level settings store. Without authentication, settings and saved repositories are shared by users of the same deployment and should not be treated as private user data.


### Exact Render deployment settings

**Backend web service** (`repotrace-backend-1c4m`):
1. Add `GITHUB_TOKEN` with your GitHub PAT.
2. Set `FRONTEND_ORIGIN` to `https://repotrace-frontend.onrender.com`.
3. Keep `GITHUB_API_BASE=https://api.github.com` or leave it unset.
4. If you attach a Render persistent disk mounted at `/var/data`, set `REPOTRACE_STORE_PATH=/var/data/phase6.json`.
5. Redeploy the backend after saving environment variables.

**Frontend static site** (`repotrace-frontend`):
1. Set `VITE_API_BASE_URL=https://repotrace-backend-1c4m.onrender.com`.
2. Trigger a new frontend build/deploy so Vite embeds the backend URL.

For local development, the Vite config proxies `/api` to `http://localhost:8000`; the frontend `.env.example` shows the equivalent direct API URL.
