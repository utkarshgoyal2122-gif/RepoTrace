
import csv, io, json
from app.repository_management import LocalStore, build_export, csv_bytes, SCHEMA_VERSION

def test_local_store_save_delete_settings_and_history(tmp_path):
    s=LocalStore(tmp_path/"state.json")
    item=s.save_repository("octo","demo")
    assert item["status"]=="not_analyzed"
    s.update_status("octo","demo","complete")
    assert s.list_repositories()[0]["last_analyzed_at"]
    s.add_history("octo","demo","complete",{"count":3})
    assert s.history("octo","demo")[0]["details"]["count"]==3
    assert s.put_settings({"theme":"dark","ignored":"x"})=={"theme":"dark"}
    assert s.get_settings()["theme"]=="dark"
    assert s.remove_repository("octo","demo") is True
    assert s.list_repositories()==[] and s.history("octo","demo")==[]

def test_csv_quotes_commas_quotes_and_newlines():
    a={"commits":{"items":[{"sha":"x","short_sha":"x","message":'fix, "quoted"\\nline',"author":"A","date":None,"url":None}]}}
    raw=csv_bytes("commits",a).decode("utf-8-sig")
    rows=list(csv.DictReader(io.StringIO(raw)))
    assert rows[0]["message"]=='fix, "quoted"\\nline'

def test_export_json_schema_and_missing_optional_modules():
    a={"repository":{"full_name":"octo/demo"},"metrics":{"languages":{"Python":12}},"tree":{"entries":[],"truncated":False},"commits":{"items":[]},"contributors":{"items":[]}}
    report=build_export("octo","demo",a)
    encoded=json.dumps(report)
    parsed=json.loads(encoded)
    assert parsed["schema_version"]==SCHEMA_VERSION
    assert "health" not in parsed["modules"]
    assert parsed["modules"]["repository_dna"]["languages"]=={"Python":12}


def test_pdf_generates_nonempty_document():
    from app.repository_management import pdf_bytes
    report=build_export("octo","demo",{"repository":{"full_name":"octo/demo","html_url":"https://github.com/octo/demo"},"metrics":{"languages":{"Python":100}},"tree":{"entries":[],"truncated":False},"commits":{"items":[]},"contributors":{"items":[]}})
    result=pdf_bytes(report)
    assert result.startswith(b"%PDF") and len(result)>500


def test_clear_repositories_also_clears_history(tmp_path):
    s = LocalStore(tmp_path / "state.json")
    s.save_repository("octo", "one")
    s.save_repository("octo", "two")
    s.add_history("octo", "one", "complete")
    assert s.clear_repositories() == 2
    assert s.list_repositories() == []
    assert s.history("octo", "one") == []


def test_report_csv_contains_repository_metadata_commits_and_contributors():
    analysis = {
        "repository": {"full_name": "octo/demo", "description": "Example project"},
        "metrics": {"file_count": 4, "languages": {"Python": 1200}},
        "commits": {"items": [{"sha": "abc", "message": "Initial commit", "author": "A"}]},
        "contributors": {"items": [{"username": "octocat", "commits": 5}]},
    }
    text = csv_bytes("report", analysis).decode("utf-8-sig")
    assert "octo/demo" in text
    assert "Initial commit" in text
    assert "octocat" in text
    assert "Python" in text
