from types import SimpleNamespace

import pytest
from google.genai import errors, types

import uploader
from scraper import Article

URL = "https://support.example.com/hc/en-us/articles/1-Demo"


class FakeStore:
    """In-memory stand-in for the File Search part of the Gemini client."""

    def __init__(self):
        self.docs = {}
        self.log = []
        self.upload_errors = []
        self.file_search_stores = self
        self.documents = SimpleNamespace(list=self.list_docs, delete=self.delete_doc)

    def list(self):
        return [types.FileSearchStore(name="stores/1", display_name=uploader.STORE_NAME)]

    def list_docs(self, parent):
        return list(self.docs.values())

    def delete_doc(self, name, config):
        self.log.append("delete")
        del self.docs[name]

    def upload_to_file_search_store(self, file_search_store_name, file, config):
        if self.upload_errors:
            raise self.upload_errors.pop(0)
        self.log.append("upload")
        name = f"docs/{len(self.log)}"
        self.docs[name] = types.Document(
            name=name,
            state=types.DocumentState.STATE_ACTIVE,
            custom_metadata=config["custom_metadata"],
        )
        return types.UploadToFileSearchStoreOperation(name="op", done=True)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(uploader.time, "sleep", lambda seconds: None)


def article(text: str, article_id: int = 1) -> Article:
    return Article(id=article_id, title="Demo", url=URL, markdown=text)


def counts(result):
    return result.added, result.updated, result.skipped, result.failed


def test_new_article_is_added_then_skipped():
    store = FakeStore()
    assert counts(uploader.sync(store, [article("v1")])) == (1, 0, 0, 0)
    assert counts(uploader.sync(store, [article("v1")])) == (0, 0, 1, 0)
    assert store.log == ["upload"]


def test_changed_article_replaces_the_old_version_after_upload():
    store = FakeStore()
    uploader.sync(store, [article("v1")])
    assert counts(uploader.sync(store, [article("v2")])) == (0, 1, 0, 0)
    assert store.log == ["upload", "upload", "delete"]
    assert len(store.docs) == 1


def test_failed_update_keeps_the_old_version_and_other_articles_continue():
    store = FakeStore()
    uploader.sync(store, [article("v1")])
    store.upload_errors = [errors.ClientError(400, {"error": {"message": "bad"}})]
    result = uploader.sync(store, [article("v2")])
    assert counts(result) == (0, 0, 0, 1)
    assert len(store.docs) == 1
    assert counts(uploader.sync(store, [article("v1"), article("x", 2)])) == (1, 0, 1, 0)


def test_rate_limited_upload_is_retried():
    store = FakeStore()
    limit = errors.ClientError(429, {"error": {"message": "slow down"}})
    store.upload_errors = [limit, limit]
    assert counts(uploader.sync(store, [article("v1")])) == (1, 0, 0, 0)


def test_failed_document_is_uploaded_again():
    store = FakeStore()
    uploader.sync(store, [article("v1")])
    next(iter(store.docs.values())).state = types.DocumentState.STATE_FAILED
    assert counts(uploader.sync(store, [article("v1")])) == (0, 1, 0, 0)
    assert len(store.docs) == 1


def test_source_line_is_added_to_sections_but_not_code():
    text = "# Demo\n\n## Step\n\n```\n## comment\n```"
    expected = f"# Demo\n\n## Step\n\nArticle URL: {URL}\n\n```\n## comment\n```"
    assert uploader.add_source_lines(text, URL) == expected
