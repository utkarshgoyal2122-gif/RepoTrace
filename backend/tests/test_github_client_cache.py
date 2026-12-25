import asyncio
from app.github_client import GitHubClient


def test_identical_requests_share_inflight_and_cache(monkeypatch):
    GitHubClient._cache.clear()
    GitHubClient._inflight.clear()
    calls = {"count": 0}

    async def fake_request(self, url, params, raw):
        calls["count"] += 1
        await asyncio.sleep(0.01)
        return {"ok": True}

    monkeypatch.setattr(GitHubClient, "_request", fake_request)

    async def scenario():
        client_a, client_b = GitHubClient(), GitHubClient()
        first, second = await asyncio.gather(
            client_a.get("repos/example/project", {"per_page": 30}),
            client_b.get("repos/example/project", {"per_page": 30}),
        )
        third = await client_a.get("repos/example/project", {"per_page": 30})
        assert first == second == third == {"ok": True}

    asyncio.run(scenario())
    assert calls["count"] == 1


def test_cache_key_distinguishes_query_parameters():
    assert GitHubClient._cache_key("https://api.github.com/repos/a/b", {"page": 1}) != (
        GitHubClient._cache_key("https://api.github.com/repos/a/b", {"page": 2})
    )
