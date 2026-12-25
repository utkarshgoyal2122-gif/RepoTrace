import pytest
from app.github_client import normalize_github_url, InvalidRepositoryURL


@pytest.mark.parametrize(
    "url,owner,name",
    [
        ("https://github.com/facebook/react", "facebook", "react"),
        ("https://github.com/facebook/react/", "facebook", "react"),
        ("https://github.com/facebook/react.git", "facebook", "react"),
        ("https://github.com/facebook/react/tree/main", "facebook", "react"),
        ("https://github.com/facebook/react/commit/abc123", "facebook", "react"),
        ("github.com/pallets/flask", "pallets", "flask"),
    ],
)
def test_normalizes_repository_urls(url, owner, name):
    parsed = normalize_github_url(url)
    assert parsed.owner == owner
    assert parsed.name == name
    assert parsed.canonical_url == f"https://github.com/{owner}/{name}"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://example.com/facebook/react",
        "https://github.com/facebook",
        "https://github.com/",
        "ftp://github.com/facebook/react",
        "https://github.com/owner/repo/unknown/path",
    ],
)
def test_rejects_invalid_urls(url):
    with pytest.raises(InvalidRepositoryURL):
        normalize_github_url(url)
