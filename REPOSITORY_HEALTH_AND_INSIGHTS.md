# RepoTrace Phase 4 — Completion Report

## Scope delivered

Only Repository Health Insights and Core Relationship Graph were added. Existing Phase 1–3 repository analysis, file evolution, fork divergence and snapshot modules were retained.

## Architecture changes

- `backend/app/insights.py`: deterministic health scoring and static source relationship extraction.
- `backend/app/main.py`: `GET /api/repositories/{owner}/{name}/health` and `GET /api/repositories/{owner}/{name}/graph` endpoints; five-minute in-memory evidence/tree and graph caches.
- `frontend/src/App.jsx`: Repository Health and Core Relationship Graph modules, metric details, filtering, selection, connected-node highlighting, file navigation, zoom and scroll-pan.
- `frontend/src/styles.css`: health breakdown and graph presentation styles.
- `backend/tests/test_phase4_insights.py`: scoring/parser regression tests.

## Health scoring methodology

Each metric is scored from 0–100 and multiplied by its listed weight. The overall score is:

`round(sum(metric_score × weight) / sum(weights for available metrics))`

Unavailable evidence (`null`) is excluded and the remaining weights are renormalized. A measured zero remains a real zero. Total weights are 100:

| Metric | Weight | Scoring rule |
|---|---:|---|
| Commit activity | 20% | `min(100, commits returned in current page × 5)`; page sample only |
| Recent maintenance | 15% | 100 ≤30 days; 75 ≤90; 50 ≤180; 25 ≤365; otherwise 0 |
| Contributor distribution | 10% | `min(100, contributors returned × 20)`; endpoint sample only |
| Open issues | 10% | 100 for 0; 75 for 1–5; 50 for 6–20; 25 for >20 |
| Open pull requests | 10% | 100 for 0; 75 for 1–5; 50 for 6–20; 25 for >20 |
| Branches | 5% | `min(100, branches discovered × 20)`; first 100 returned |
| Documentation | 10% | 100 if README/docs/contributing/license marker detected; else 0 |
| Tests | 10% | 100 if conventional test directory or test/spec filename detected; else 0 |
| Project configuration | 5% | 100 if recognized project/build configuration found; else 0 |
| Dependency metadata | 5% | 100 if recognized dependency manifest/lockfile found; else 0 |

These are transparent repository signals, not validated quality benchmarks. In particular, issue/PR counts are not a backlog-quality judgement; quiet commit history does not prove abandonment; missing metrics are not negative results. Commit activity is based on the fetched analysis page, not a full historical census. GitHub's open issue count includes pull requests. The branch endpoint is capped at 100 results.

## Relationship extraction

- Python: standard-library `ast` parses `import` and `from ... import` statements and resolves matching repository `.py`/`__init__.py` paths.
- JavaScript/TypeScript: conservative static matching for import, re-export-from and CommonJS `require()` specifiers; relative paths and common extensions/index files are resolved.
- Java: explicit `import` statements are mapped to matching `.java` paths.
- C/C++: quoted local `#include "..."` statements are mapped to repository paths.
- Edges are directed from the importing/includer file to the dependency file. Circular relationships are retained.
- External packages are not represented as repository file nodes. Exports are not separate symbol nodes. Dynamic imports, complex aliases, Java wildcard package expansion, C/C++ system headers and preprocessor-dependent paths are not fully resolved.
- Repository code is downloaded as text and never executed. Files larger than 500 KB are skipped for content parsing. The graph endpoint defaults to 250 files and allows at most 500; edges are capped at 4,000. A truncated Git tree is reported. Unsupported extensions and parser failures are surfaced in graph statistics.

## Performance

Tree/evidence metadata and parsed graph responses are cached in-process for five minutes. Blob retrieval is concurrent with a 12-request semaphore. Graph construction is bounded by file and edge limits. Frontend search/language/type filters are applied before SVG rendering. This is an in-memory per-process cache, not a shared distributed cache; no dedicated background worker is introduced in this phase.

## Tests

- `PYTHONPATH=. pytest -q`: **28 passed** (24 pre-existing Phase 1–3 tests plus 4 Phase 4 tests).
- `python -m compileall -q app`: passed.
- Added checks for weighted score calculation and unavailable-vs-zero behavior, Python and TypeScript edges, circular imports, malformed Python syntax, unsupported extensions, Java imports and C++ local includes.
- Frontend production build was not run because `frontend/node_modules` is not present in the supplied archive; install dependencies and run `npm run build` before deployment.
- Live GitHub integration, large-repository timing, actual browser graph rendering and interaction performance require manual testing with a GitHub token/rate-limit conditions and a browser; they were not claimed as verified here.

## Manual testing

1. Start the backend from `backend/` with the documented environment and `uvicorn app.main:app --reload`.
2. In `frontend/`, run `npm install` and `npm run dev`.
3. Analyze a public GitHub repository, open **Repository Health**, and verify weights total 100, formulas and evidence are visible, and unavailable values show N/A rather than zero.
4. Open **Core Relationship Graph**. Search a file, filter language and relationship type, select a node, inspect incoming/outgoing edges, use zoom and scroll to pan, then open the GitHub file link.
5. Test repositories containing Python, JS/TS, Java, C/C++, circular imports, invalid Python, unsupported extensions and more than 500 source files. Confirm the truncation/limitation indicators and inspect browser performance.
6. Compare the API health response's weighted formula manually using only non-null metric values.

## Known limitations

The health heuristics are intentionally simple and do not assess code correctness, vulnerabilities, CI success, code review quality, dependency freshness or actual test execution. Parser matching is static and conservative, not a complete language-semantic analysis. Graph node placement is a lightweight grid layout rather than a force-directed layout. Scrollbars provide pan; there is no touch/drag canvas gesture. The caches are process-local and are reset on restart.
