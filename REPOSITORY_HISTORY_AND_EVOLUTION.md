# RepoTrace — Phase 3 Completion Report

## Scope delivered

Implemented only the three requested Phase 3 modules: File Evolution, Fork Divergence and Repository Time Machine. Existing Phase 1 validation and Phase 2 dashboard, overview, commit explorer, contributor analytics and Repository DNA remain in place.

## Features

### File Evolution
- Browse files from the existing Phase 2 repository tree; enter a path manually to inspect deleted or renamed paths that are no longer in the current tree.
- Paginated, chronological path-filtered commit history.
- Author, date, short/full SHA, status, rename source and additions/deletions/changes where GitHub supplies them.
- Historical file content retrieved against the exact commit SHA.
- Binary, missing, directory, non-UTF-8 and oversized content states.
- Unified text diff between two selected revisions.
- Rename detection is best-effort and uses GitHub's `previous_filename` metadata.

### Fork Divergence
- Lists public forks from GitHub's forks endpoint.
- Verifies direct parent repository identity before requesting a comparison.
- Uses GitHub compare API for merge base, ahead/behind counts, compare status and returned unique commits.
- Unverified relationships and unavailable comparisons are shown as unavailable; names are never used to infer a relationship.
- Ahead/behind comparison is currently against the root repository default branch and each fork's default branch.

### Repository Time Machine
- Lists up to 100 branches and 100 tags.
- Loads historical trees by the exact commit/ref SHA.
- Historical file tree entries can be selected to inspect content at that same snapshot.
- Date resolver selects the latest commit at or before the chosen UTC date.
- Compares two historical trees by path and Git blob SHA, reporting added, removed and modified files.
- Truncated tree responses produce an incomplete result instead of a false complete comparison.

## Algorithms and data accuracy

- File history: GitHub `commits?path=...` followed by per-commit details for matching file metadata. Status and line-change counts are shown only when returned by GitHub; missing metadata is labelled `unknown`.
- File content: GitHub Contents API queried with the selected revision. No current-branch fallback is used.
- File compare: Python unified diff over the two exact UTF-8 text contents. Diff is unavailable if either revision is missing, binary, oversized or not UTF-8.
- Fork divergence: GitHub parent metadata verification followed by `compare/{base}...{owner}:{head}`. GitHub's merge base and ahead/behind fields are authoritative; compare failures are surfaced per fork.
- Snapshot comparison: set comparison of file paths and blob SHAs from each recursive Git tree. A changed blob SHA at a shared path is classified as modified.
- Date resolution: latest commit returned by GitHub at or before 23:59:59 UTC on the selected date; it is a commit snapshot, not a continuous filesystem state.

## API endpoints added

- `GET /api/repositories/{owner}/{name}/files/history?path=...&page=1&per_page=30`
- `GET /api/repositories/{owner}/{name}/files/content?path=...&ref=...`
- `GET /api/repositories/{owner}/{name}/files/compare?path=...&base=...&head=...`
- `GET /api/repositories/{owner}/{name}/fork-divergence?page=1&per_page=30`
- `GET /api/repositories/{owner}/{name}/refs`
- `GET /api/repositories/{owner}/{name}/snapshots/{ref}`
- `GET /api/repositories/{owner}/{name}/snapshot-compare?base=...&head=...`
- `GET /api/repositories/{owner}/{name}/snapshot-by-date?date=YYYY-MM-DD`

`GET /api/health` now reports phase 3. The repository validation contract and Phase 2 analysis/commit endpoints are preserved.

## Files changed / added

- Modified `backend/app/main.py` — Phase 3 API routes and health version.
- Added `backend/app/history.py` — file history, content, fork and snapshot services with in-process TTL cache.
- Modified `backend/tests/test_api_phase2.py` — health test now expects phase 3; existing Phase 2 contract tests retained.
- Added `backend/tests/test_api_phase3.py` — endpoint and snapshot-comparison tests.
- Modified `frontend/src/App.jsx` — three new modules, shared navigation and historical revision interactions.
- Modified `frontend/src/styles.css` — responsive timeline, fork, revision and diff styling.
- Modified `README.md` — Phase 3 API, behavior, limitations and manual checks.
- Added `PHASE3_COMPLETION_REPORT.md` — this report.

## Database changes

None. RepoTrace currently has no database. Phase 3 uses a small process-local cache with a three-minute TTL; it is cleared when the backend process restarts.

## Tests and build verification

- Python compile check: passed.
- Backend pytest suite: **24 passed**.
- Frontend JSX/TSX parser transpilation check: **0 syntax diagnostics**.
- Full Vite production build: not verified. `npm install` timed out in this environment before dependencies could be installed. Run `npm install` and `npm run build` locally to complete that check.
- Live GitHub integration/manual tests were not run in this environment; use the manual checks below with public repositories.

## Limitations

- GitHub API rate limits and endpoint availability apply. File history may make one commit-detail request per returned commit, so deep pagination can be API-intensive; responses are cached for three minutes.
- The cache is per-process, not shared between workers or persisted.
- Fork analysis currently compares default branches, not every named branch. Only direct parent relationships matching the analyzed repository are compared.
- The fork list is paginated by the API; the UI currently loads the first 30 forks.
- Branch/tag discovery loads the first 100 of each. Historical trees are capped to the first 20,000 returned entries for UI/API payload size.
- GitHub may truncate recursive trees. Snapshot comparisons are explicitly marked incomplete when either tree is truncated.
- File previews are limited to 1 MB and UTF-8 text. Binary and larger files are not rendered.
- Historical language byte composition is not calculated. The GitHub Languages endpoint describes the current repository, not arbitrary historical tree states.
- Historical line counts are not calculated; file blobs are not all downloaded and parsed.
- Rename detection is GitHub-provided best effort, not an independent similarity algorithm.
- Date resolution uses UTC and resolves to the latest commit on/before the date, rather than constructing an exact timestamped filesystem state.

## Manual testing instructions

1. Start the backend and frontend using the root README instructions.
2. Analyze a small public repository such as `pallets/flask`; open File Evolution, select `README.md`, page through history, inspect a revision and compare two SHAs.
3. Enter a path that was deleted or renamed and confirm historical content is reported missing at revisions where it no longer exists.
4. Select a binary file (for example an image) and verify the explicit binary preview state.
5. Analyze a repository with public forks; verify the parent identity and inspect ahead/behind/common-ancestor results. Try a fork whose compare endpoint is unavailable.
6. In Time Machine, load a branch, a tag, a raw commit SHA and a date-resolved SHA. Click a historical file to inspect its content at that revision.
7. Compare two snapshots and inspect added/removed/modified path lists. Test a large repository with a potentially truncated tree.
8. Test an empty repository, missing metadata, API rate limits and narrow mobile widths.

## Phase boundary

No Repo Health, Relationship Graph, advanced AI analysis, File Evolution extensions beyond the described scope, or other future modules have been added.
