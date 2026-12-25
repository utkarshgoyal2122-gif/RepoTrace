# RepoTrace — Security, reliability and verification notes

## Implemented in this upgrade

- GitHub REST requests use the backend-only `GITHUB_TOKEN` environment variable. The token is never returned to the frontend or included in status responses.
- The operational status endpoint validates a configured token against GitHub's authenticated `/user` endpoint and reports whether a token is configured/valid without returning its value.
- GitHub REST responses are cached in-process for three minutes. Concurrent identical requests are coalesced; cache keys include query parameters and distinguish raw responses.
- Cache size is bounded. Transient network/server failures and secondary-rate-limit responses with `Retry-After` receive a maximum of two short retries.
- Exhausted primary rate limits are surfaced with the reset timestamp and are not retried endlessly. The client records `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset`.
- Analysis now avoids repeated README requests and calculates commit-page continuation before applying local message filtering.
- Existing security headers and CSV formula neutralization remain in place.
- Unified CSV report export includes repository metadata, metrics, language totals, commit rows and contributor rows.
- Saved repositories and history can be cleared through an explicit destructive action.
- Appearance preferences are persisted locally to avoid a theme flash; backend settings continue to store the deployment's preferences.
- Saved repository persistence remains the existing local JSON adapter. It is not account-scoped and is not a substitute for a transactional database.

## Verification

- Backend tests: `python -m pytest -q` — **53 passed**.
- Python compilation: `python -m compileall -q app tests` — passed.
- Frontend build: **not verified**. The supplied archive did not include `node_modules`; `npm install` did not complete within the available execution window, so `npm run build` could not be run.
- Live GitHub token validation, live repository analysis, browser/responsive checks and Render deployment: **not performed**.

## Deployment configuration

Set these variables on the **backend** Render service:

- `GITHUB_TOKEN` — a GitHub Personal Access Token; never put it in frontend environment variables.
- `FRONTEND_ORIGIN=https://repotrace-frontend.onrender.com`
- `GITHUB_API_BASE=https://api.github.com` (optional; this is the default).
- `REPOTRACE_STORE_PATH` — optional path on a mounted Render persistent disk if local JSON persistence must survive instance replacement.
- `OPENAI_API_KEY`, `OPENAI_MODEL`, and `OPENAI_BASE_URL` only if the existing optional repository explainer endpoint is retained/used.

The frontend can keep `VITE_API_BASE_URL` unset when using the existing same-origin proxy/deployment configuration; otherwise point it at the backend service URL. Do not place GitHub credentials in `VITE_*` variables.

## Remaining production limitations

- There is no user authentication or authorization. Saved repositories and settings are shared by users of one backend deployment.
- The JSON store is process-local file persistence, not a database; it is not safe for concurrent multi-worker writes and does not synchronize across Render instances. Use a database and user-scoped records before exposing private or multi-user data.
- GitHub caching is process-local. Separate Render instances do not share cache entries.
- Private repository analysis is still unsupported by the current application contract.
- The frontend must still be built and exercised in a browser before considering this release production-verified.
