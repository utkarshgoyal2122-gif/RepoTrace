from fastapi.testclient import TestClient
from app.main import app
import app.main as main

client = TestClient(app)


def test_health_reports_current_phase_seven():
    response = client.get('/api/health')
    assert response.status_code == 200
    assert response.json()['phase'] == 7


def test_validation_contract_is_preserved(monkeypatch):
    async def fake_repo(owner, name):
        return {
            'owner': {'login': owner}, 'name': name, 'full_name': f'{owner}/{name}',
            'default_branch': 'main', 'visibility': 'public', 'private': False,
            'stargazers_count': 12, 'forks_count': 3, 'subscribers_count': 4,
            'open_issues_count': 2, 'language': 'Python', 'html_url': f'https://github.com/{owner}/{name}',
        }
    monkeypatch.setattr(main, 'fetch_public_repository', fake_repo)
    response = client.post('/api/repositories/validate', json={'url':'https://github.com/example/project'})
    assert response.status_code == 200
    assert response.json()['full_name'] == 'example/project'
    assert response.json()['stars'] == 12


def test_analysis_route_returns_shared_analysis_payload(monkeypatch):
    async def fake_analysis(owner, name, page, per_page, q, author, since, until, sort):
        return {'repository': {'full_name': f'{owner}/{name}'}, 'metrics': {'file_count': 0}, 'commits': {'items': [], 'page': page, 'per_page': per_page, 'has_more': False}, 'contributors': {'items': []}, 'tree': {'entries': [], 'truncated': False}}
    monkeypatch.setattr(main, 'fetch_analysis', fake_analysis)
    response = client.get('/api/repositories/example/project/analysis?page=2&per_page=10')
    assert response.status_code == 200
    assert response.json()['commits']['page'] == 2
    assert response.json()['metrics']['file_count'] == 0


def test_commit_detail_route_returns_diff_payload(monkeypatch):
    async def fake_detail(owner, name, sha):
        return {'sha': sha, 'commit': {'message':'test change'}, 'stats': {'additions': 2, 'deletions': 1, 'total': 3}, 'files': [], 'html_url':'https://github.com/example/project/commit/abc'}
    monkeypatch.setattr(main, 'fetch_commit_detail', fake_detail)
    response = client.get('/api/repositories/example/project/commits/abc')
    assert response.status_code == 200
    assert response.json()['stats']['additions'] == 2
