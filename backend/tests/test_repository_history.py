from fastapi.testclient import TestClient
import app.main as main
from app.main import app

client = TestClient(app)


def test_file_history_route(monkeypatch):
    async def fake(*args):
        return {'path': 'src/a.py', 'items': [{'sha': 'abc'}], 'page': 1}
    monkeypatch.setattr(main, 'get_file_history', fake)
    response = client.get('/api/repositories/o/r/files/history?path=src%2Fa.py')
    assert response.status_code == 200
    assert response.json()['items'][0]['sha'] == 'abc'


def test_file_content_route_encodes_unavailable_content(monkeypatch):
    async def fake(*args):
        return {'path': 'image.png', 'ref': 'abc', 'type': 'binary', 'content': None, 'reason': 'Binary file preview is not supported.'}
    monkeypatch.setattr(main, 'get_file_revision', fake)
    response = client.get('/api/repositories/o/r/files/content?path=image.png&ref=abc')
    assert response.status_code == 200
    assert response.json()['type'] == 'binary'


def test_fork_divergence_route(monkeypatch):
    async def fake(*args):
        return {'items': [], 'repository': 'o/r'}
    monkeypatch.setattr(main, 'get_forks', fake)
    response = client.get('/api/repositories/o/r/fork-divergence')
    assert response.status_code == 200


def test_snapshot_compare_route(monkeypatch):
    async def fake(*args):
        return {'complete': True, 'added': ['new.py'], 'removed': [], 'modified': []}
    monkeypatch.setattr(main, 'compare_snapshots', fake)
    response = client.get('/api/repositories/o/r/snapshot-compare?base=abc&head=def')
    assert response.status_code == 200
    assert response.json()['added'] == ['new.py']


def test_snapshot_date_resolution_route(monkeypatch):
    async def fake(*args):
        return {'date': '2024-01-02', 'found': True, 'sha': 'deadbeef'}
    monkeypatch.setattr(main, 'resolve_snapshot_date', fake)
    response = client.get('/api/repositories/o/r/snapshot-by-date?date=2024-01-02')
    assert response.status_code == 200
    assert response.json()['sha'] == 'deadbeef'


def test_snapshot_comparison_uses_blob_shas(monkeypatch):
    import app.repository_history as history
    async def fake_snapshot(owner, name, ref):
        if ref == 'base-unique':
            entries = [
                {'path': 'keep.txt', 'type': 'blob', 'sha': 'same'},
                {'path': 'old.txt', 'type': 'blob', 'sha': 'old'},
            ]
        else:
            entries = [
                {'path': 'keep.txt', 'type': 'blob', 'sha': 'same'},
                {'path': 'new.txt', 'type': 'blob', 'sha': 'new'},
                {'path': 'change.txt', 'type': 'blob', 'sha': 'new-sha'},
            ]
        return {'tree': {'entries': entries, 'truncated': False}}
    monkeypatch.setattr(history, 'get_snapshot', fake_snapshot)
    result = __import__('asyncio').run(history.compare_snapshots('phase3test', 'repo', 'base-unique', 'head-unique'))
    assert result['added'] == ['change.txt', 'new.txt']
    assert result['removed'] == ['old.txt']
    assert result['modified'] == []


def test_file_compare_route(monkeypatch):
    async def fake(*args):
        return {'path': 'a.txt', 'complete': True, 'diff': '--- a\n+++ b'}
    monkeypatch.setattr(main, 'compare_file_revisions', fake)
    response = client.get('/api/repositories/o/r/files/compare?path=a.txt&base=abc&head=def')
    assert response.status_code == 200
    assert response.json()['complete'] is True


def test_unified_file_diff_uses_exact_revisions(monkeypatch):
    import app.repository_history as history
    async def fake_revision(owner, name, path, ref):
        content = 'line one\nline two\n' if ref == 'base-file-diff' else 'line one\nchanged line\n'
        return {'path': path, 'ref': ref, 'type': 'file', 'content': content}
    monkeypatch.setattr(history, 'get_file_revision', fake_revision)
    result = __import__('asyncio').run(history.compare_file_revisions('o', 'r', 'a.txt', 'base-file-diff', 'head-file-diff'))
    assert result['complete'] is True
    assert '-line two' in result['diff']
    assert '+changed line' in result['diff']
