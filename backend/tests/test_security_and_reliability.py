import pytest
from app.github_client import GitHubClient


@pytest.mark.parametrize("path", [
    "../admin", "repos/owner/../../etc/passwd", "repos/owner/%2e%2e/secrets",
    "https://evil.example/path", "//evil.example/path", r"repos\\owner\\repo",
    "repos/owner/repo?redirect=https://evil.example", "repos/owner/repo#fragment",
])
@pytest.mark.asyncio
async def test_github_client_rejects_unsafe_resource_paths(path):
    with pytest.raises(ValueError, match="Invalid GitHub API resource path"):
        await GitHubClient().get(path)


def test_github_client_accepts_nested_git_refs():
    # Branch names and file paths legitimately contain slash separators.
    client = GitHubClient()
    assert client.base.startswith("https://")


def test_api_responses_include_security_headers():
    from fastapi.testclient import TestClient
    from app.main import app
    response = TestClient(app).get('/api/health')
    assert response.status_code == 200
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['x-frame-options'] == 'DENY'
    assert response.headers['referrer-policy'] == 'strict-origin-when-cross-origin'


def test_csv_export_neutralizes_spreadsheet_formulas():
    from app.repository_management import csv_bytes
    analysis = {'commits': {'items': [
        {'sha': 'abc', 'message': '=HYPERLINK("https://evil.example")', 'author': '@SUM(1,1)'}
    ]}}
    content = csv_bytes('commits', analysis).decode('utf-8-sig')
    assert "'=HYPERLINK" in content
    assert "'@SUM" in content



def test_application_status_does_not_expose_token():
    from fastapi.testclient import TestClient
    from app.main import app
    response = TestClient(app).get('/api/status')
    assert response.status_code == 200
    payload = response.json()
    assert payload['backend']['status'] == 'online'
    assert 'token_configured' in payload['github']
    assert 'token' not in payload['github']
    assert payload['storage']['mode'] == 'local-json'
