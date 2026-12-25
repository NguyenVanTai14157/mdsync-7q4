import json

import pytest
import requests

import report
from uploader import SyncResult

RESULT = SyncResult(added=1, updated=2, skipped=3, failed=0, chunks=4)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GIST_TOKEN", raising=False)
    monkeypatch.delenv("GIST_ID", raising=False)


def test_writes_counts_without_publishing_by_default(monkeypatch):
    monkeypatch.setattr(requests, "patch", lambda *a, **k: pytest.fail("published"))
    report.save_report(RESULT)
    saved = json.loads(report.REPORT_FILE.read_text())
    assert saved.pop("finished_at").endswith("+00:00")
    assert saved == {
        "added": 1,
        "updated": 2,
        "skipped": 3,
        "failed": 0,
        "chunks_estimated": 4,
    }


def test_publishing_failure_does_not_raise(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError("offline")

    monkeypatch.setenv("GIST_TOKEN", "test")
    monkeypatch.setenv("GIST_ID", "test")
    monkeypatch.setattr(requests, "patch", fail)
    report.save_report(RESULT)
    assert report.REPORT_FILE.exists()
