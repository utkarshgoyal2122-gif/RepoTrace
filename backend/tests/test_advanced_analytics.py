from datetime import datetime, timezone, timedelta
from app.advanced_analytics import _age_days, _metrics, _path_checks


def test_age_days_handles_missing_and_iso_dates():
    assert _age_days(None) is None
    assert _age_days((datetime.now(timezone.utc)-timedelta(days=10)).isoformat()) in range(9,12)


def test_metrics_marks_capped_activity_and_contributors_unavailable():
    snapshot = {
        "repository": {"stargazers_count": 10, "forks_count": 2, "subscribers_count": 1,
                       "created_at": "2020-01-01T00:00:00Z", "pushed_at": "2024-01-01T00:00:00Z"},
        "activity": [{}] * 100, "contributors": [{}] * 100,
        "files": [{"path": "README.md"}], "directories": [],
        "tree": {"truncated": False}, "checks": {"documentation": True, "tests": False},
        "languages": {"Python": 1000}
    }
    metrics = _metrics(snapshot)
    assert metrics["commits_90d"]["available"] is False
    assert metrics["contributors_returned"]["available"] is False
    assert metrics["files"]["value"] == 1
    assert metrics["documentation"]["value"] is True
    assert metrics["tests"]["value"] is False
    assert metrics["tests"]["available"] is True


def test_truncated_tree_makes_file_and_directory_counts_unavailable():
    snapshot = {
        "repository": {"stargazers_count": 0, "forks_count": 0, "subscribers_count": 0,
                       "created_at": None, "pushed_at": None},
        "activity": [], "contributors": [], "files": [{"path": "a.py"}],
        "directories": [], "tree": {"truncated": True},
        "checks": {"documentation": False, "tests": False}, "languages": {}
    }
    metrics = _metrics(snapshot)
    assert metrics["files"]["available"] is False
    assert metrics["directories"]["available"] is False
    assert metrics["tree_truncated"]["value"] is True
    assert metrics["tests"]["available"] is False
    assert metrics["documentation"]["available"] is False


def test_path_checks_recognizes_common_test_and_documentation_conventions():
    checks = _path_checks([
        "README.md",
        "src/components/Button.test.jsx",
        "backend/test_api.py",
        "docs/architecture.md",
    ])
    assert checks["documentation"] is True
    assert checks["tests"] is True
    assert checks["readme_path"] == "README.md"


def test_path_checks_does_not_claim_missing_markers_when_tree_is_truncated():
    checks = _path_checks(["src/index.js"], tree_truncated=True)
    assert checks["documentation"] is False
    assert checks["tests"] is False
