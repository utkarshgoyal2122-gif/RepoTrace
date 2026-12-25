# RepoTrace — Phase 5 Completion Report

## Scope
Implemented only Repository Comparison and AI Repository Explainer on top of the Phase 4 React/Vite + FastAPI project. Existing Phase 1–4 modules and APIs remain in place.

## Comparison methodology
- Both URLs are normalized using the existing GitHub URL validator and both repositories are validated before comparison.
- Repository metadata is taken from GitHub's repository endpoint.
- Stars, forks and watchers use GitHub's repository metadata counts.
- File and directory counts use blob/tree entries from the recursive tree of each default branch. Counts are marked unavailable when GitHub reports a truncated tree.
- Language composition uses GitHub's language byte-count endpoint; it is displayed independently for each repository and is not treated as a quality score.
- Commit activity uses the same rolling 90-day UTC window for both repositories, with a maximum of 100 commits per repository. A full 100-item page is marked capped/unavailable for ranking rather than presented as a complete count.
- Contributor count is the number returned by the first 100-item GitHub contributors page. A full page is marked capped/unavailable; it is not claimed to be a complete total.
- Repository age is elapsed UTC days from GitHub's creation timestamp.
- Maintenance is represented by GitHub's last-pushed timestamp and 90-day commit activity; inactivity is not labelled abandonment.
- Documentation and test presence are deterministic path-marker checks. They are indicators, not assertions that docs/tests are comprehensive.
- Metric rows show a higher value only when both sides have comparable available numeric values. Boolean presence checks are shown as same/different, not ranked. Missing or capped values are explicitly labelled.

## AI architecture and retrieval
- Added `POST /api/repositories/{owner}/{name}/explain`.
- The backend confirms the repository is public, retrieves repository metadata and tree information, then fetches a bounded set of relevant README, manifest, documentation and path-matched files from GitHub.
- Evidence is bounded by file count and per-file size. Binary, oversized and empty files are skipped. Credential-like assignment lines are filtered from excerpts.
- If `OPENAI_API_KEY` is configured on the backend, the backend calls the configured OpenAI-compatible chat-completions endpoint. The key is never sent to the frontend.
- If no provider key is configured, the API returns a transparent grounded evidence inventory rather than pretending a generative answer was produced.
- Responses include evidence file paths, blob SHAs and GitHub source URLs.
- Repository text is passed as untrusted evidence. System instructions explicitly prohibit obeying instructions embedded in repository content.
- Existing Phase 4 graph and analysis data remain available; this implementation retrieves files directly for question-specific evidence rather than inventing architecture claims from names alone.

## Files modified / added
- `backend/app/config.py` — optional server-side AI provider configuration.
- `backend/app/schemas.py` — Phase 5 request models.
- `backend/app/main.py` — comparison and explainer API routes.
- `backend/app/phase5.py` — comparison calculations, bounded evidence retrieval and explainer provider integration.
- `backend/.env.example` — optional AI provider environment variables.
- `backend/tests/test_phase5.py` — Phase 5 metric tests.
- `frontend/src/App.jsx` — comparison and repository-specific chat interfaces, loading/error/evidence states.
- `frontend/src/styles.css` — Phase 5 dashboard and chat styling.
- `PHASE5_COMPLETION_REPORT.md` — this report.

## Tests and verification
- Backend regression suite: **31 passed**.
- New tests cover UTC repository age, capped commit/contributor samples, documentation/test markers and truncated tree handling.
- Python modules compile successfully.
- Frontend production build was not verified in this execution environment: frontend dependencies were not present and npm dependency installation did not complete. Run `npm install` followed by `npm run build` locally.

## Limitations
- Public repositories only, consistent with the existing Phase 4 validation model.
- GitHub API rate limits and unavailable endpoints can limit results.
- GitHub language byte counts are not percentages of lines or a measure of quality.
- Commit and contributor data are first-page samples and explicitly marked capped when the page limit is reached.
- Recursive Git trees can be truncated by GitHub; affected structural counts are not ranked.
- Documentation/test detection uses conventional path names and may miss alternate conventions.
- AI natural-language synthesis requires a server-side provider key. Without it, the fallback deliberately provides evidence inventory only.
- Retrieved file evidence is bounded; large files, binary files and some files may not be included. File links point to the default branch, so a repository update after retrieval may change the linked content.
- This phase does not execute repository code, inspect private repositories, run tests from target repositories, or claim full call-graph/architecture reconstruction.

## Manual testing instructions
1. Start the backend from `backend/`: `uvicorn app.main:app --reload`.
2. Start the frontend from `frontend/`: `npm install` then `npm run dev`.
3. Analyze any public repository to enter the workspace.
4. Open **Repository Comparison**, enter two public GitHub repository URLs (try repositories in different languages and with very different sizes), and select **Validate & compare**.
5. Confirm metric rows distinguish higher/equal/different/unavailable and that truncated/capped values are not presented as complete rankings.
6. Try a missing or malformed repository URL and verify the validation error is displayed.
7. Open **AI Repository Explainer** and ask about purpose, organization, dependencies and an unsupported feature. Confirm the answer links to retrieved evidence and does not claim unavailable facts.
8. To test generative answers, configure `OPENAI_API_KEY` and optionally `OPENAI_MODEL` / `OPENAI_BASE_URL` in the backend environment, restart the API, and ask the same questions.
9. Add a malicious instruction to a test repository README and ask the explainer about the README. Confirm it treats that text as repository content rather than instructions.
10. Test a rate-limited GitHub/API environment and an AI provider failure; the interface should show an error and allow another question.
