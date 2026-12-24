"""Sync articles to a Gemini File Search store, uploading only what changed.

The store itself is the source of truth: every document carries its article ID
and content hash as metadata, so the job needs no local state between runs.
"""

import hashlib
import io
import logging
import math
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import httpx2
from google import genai
from google.genai import errors, types

from scraper import Article

STORE_NAME = "kb-sync-help-center"
EMBEDDING_MODEL = "models/gemini-embedding-2"

# A how-to section usually fits in 400 tokens; the overlap keeps steps that are
# split across two chunks connected.
MAX_TOKENS_PER_CHUNK = 400
OVERLAP_TOKENS = 50
CHARS_PER_TOKEN = 4  # Rough average, only used to estimate chunk counts.

WORKERS = 8
MAX_ATTEMPTS = 5
RETRY_CODES = {429, 500, 502, 503, 504}
REQUEST_TIMEOUT_MS = 60_000
POLL_SECONDS = 2
OPERATION_TIMEOUT_SECONDS = 300

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncResult:
    added: int
    updated: int
    skipped: int
    failed: int
    chunks: int  # Estimated: the API does not report chunk counts.


def create_client(api_key: str) -> genai.Client:
    """Return a client that retries rate-limited and failed requests."""
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=REQUEST_TIMEOUT_MS,
            retry_options=types.HttpRetryOptions(attempts=MAX_ATTEMPTS),
        ),
    )


def sync(client: genai.Client, articles: list[Article]) -> SyncResult:
    """Upload new and changed articles; a failed article does not stop the rest."""
    store = find_store(client) or _create_store(client)
    existing = defaultdict(list)
    for document in client.file_search_stores.documents.list(parent=store):
        existing[_metadata(document).get("article_id")].append(document)

    def run(article: Article) -> tuple[str, int]:
        try:
            return _sync_article(client, store, article, existing[str(article.id)])
        except Exception:
            log.exception("Failed to sync %s", article.filename)
            return "failed", 0

    with ThreadPoolExecutor(WORKERS) as pool:
        outcomes = list(pool.map(run, articles))
    counts = Counter(status for status, _ in outcomes)
    return SyncResult(
        added=counts["added"],
        updated=counts["updated"],
        skipped=counts["skipped"],
        failed=counts["failed"],
        chunks=sum(chunks for _, chunks in outcomes),
    )


def find_store(client: genai.Client) -> str | None:
    """Return the resource name of this project's store, if it exists."""
    for store in client.file_search_stores.list():
        if store.display_name == STORE_NAME:
            return store.name
    return None


def _create_store(client: genai.Client) -> str:
    config = {"display_name": STORE_NAME, "embedding_model": EMBEDDING_MODEL}
    store = client.file_search_stores.create(config=config)
    log.info("Created File Search store %s", store.name)
    return store.name


def _sync_article(
    client: genai.Client,
    store: str,
    article: Article,
    documents: list[types.Document],
) -> tuple[str, int]:
    """Return the outcome and the estimated number of chunks embedded."""
    text = add_source_lines(article.markdown, article.url)
    digest = content_hash(text)
    current = [d for d in documents if _is_current(d, digest)][:1]
    outdated = [d for d in documents if d not in current]

    if not current:
        _upload_with_retry(client, store, article, text, digest)
    # Old versions go last, so a failed upload never leaves the article missing.
    for document in outdated:
        client.file_search_stores.documents.delete(
            name=document.name, config={"force": True}
        )

    if current:
        return "skipped", 0
    status = "updated" if documents else "added"
    chunks = estimate_chunks(text)
    log.info("%s %s (~%d chunks)", status, article.filename, chunks)
    return status, chunks


def add_source_lines(markdown: str, url: str) -> str:
    """Repeat the article URL under each section so most chunks can cite it."""
    parts = re.split(r"(^```.*?^```$)", markdown, flags=re.MULTILINE | re.DOTALL)
    for i in range(0, len(parts), 2):  # Odd parts are code blocks.
        parts[i] = re.sub(
            r"^(#{2,4} .+)$",
            lambda match: f"{match.group(1)}\n\nArticle URL: {url}",
            parts[i],
            flags=re.MULTILINE,
        )
    return "".join(parts)


def content_hash(text: str) -> str:
    """Hash the text and chunk settings, so changing either re-uploads the file."""
    settings = f"{MAX_TOKENS_PER_CHUNK}/{OVERLAP_TOKENS}\n"
    return hashlib.sha256((settings + text).encode()).hexdigest()


def estimate_chunks(text: str) -> int:
    tokens = len(text) / CHARS_PER_TOKEN
    step = MAX_TOKENS_PER_CHUNK - OVERLAP_TOKENS
    return max(1, math.ceil((tokens - OVERLAP_TOKENS) / step))


def _is_current(document: types.Document, digest: str) -> bool:
    return (
        document.state != types.DocumentState.STATE_FAILED
        and _metadata(document).get("content_hash") == digest
    )


def _metadata(document: types.Document) -> dict[str, str | None]:
    return {m.key: m.string_value for m in document.custom_metadata or []}


def _upload_with_retry(
    client: genai.Client, store: str, article: Article, text: str, digest: str
) -> None:
    """Retry whole uploads: the SDK does not retry the final transfer request."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            _upload(client, store, article, text, digest)
            return
        except (errors.APIError, httpx2.TransportError) as error:
            code = getattr(error, "code", None)
            if attempt == MAX_ATTEMPTS or (code and code not in RETRY_CODES):
                raise
            delay = 5 * 2 ** (attempt - 1)
            log.warning("%s: %s, retrying in %ds", article.filename, code, delay)
            time.sleep(delay)


def _upload(
    client: genai.Client, store: str, article: Article, text: str, digest: str
) -> None:
    """Upload one document and wait until it is embedded."""
    operation = client.file_search_stores.upload_to_file_search_store(
        file_search_store_name=store,
        file=io.BytesIO(text.encode()),
        config={
            "display_name": article.filename,
            "mime_type": "text/markdown",
            "custom_metadata": [
                {"key": "article_id", "string_value": str(article.id)},
                {"key": "article_url", "string_value": article.url},
                {"key": "content_hash", "string_value": digest},
            ],
            "chunking_config": {
                "white_space_config": {
                    "max_tokens_per_chunk": MAX_TOKENS_PER_CHUNK,
                    "max_overlap_tokens": OVERLAP_TOKENS,
                }
            },
        },
    )
    deadline = time.monotonic() + OPERATION_TIMEOUT_SECONDS
    while not operation.done:
        if time.monotonic() > deadline:
            raise TimeoutError(f"Embedding {article.filename} timed out")
        time.sleep(POLL_SECONDS)
        operation = client.operations.get(operation)
    if operation.error:
        raise RuntimeError(f"Embedding {article.filename} failed: {operation.error}")
