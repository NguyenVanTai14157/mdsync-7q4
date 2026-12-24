"""Download help-center articles through the public Zendesk API."""

import logging
from dataclasses import dataclass
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from converter import article_to_markdown

API_URL = "https://support.optisigns.com/api/v2/help_center/en-us/articles"
PAGE_SIZE = 100
TIMEOUT_SECONDS = 30

# Always synced, even when not recently updated: "How to Use YouTube with OptiSigns".
PINNED_ARTICLE_IDS = (360051014713,)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    url: str
    markdown: str

    @property
    def filename(self) -> str:
        """Zendesk's own "<id>-<title>" slug, which is unique per article."""
        return f"{self.url.rstrip('/').rsplit('/', 1)[-1]}.md"


def scrape(limit: int, output_dir: Path) -> list[Article]:
    """Fetch the latest articles, save each one as Markdown, and return them."""
    output_dir.mkdir(parents=True, exist_ok=True)
    articles = []
    for raw in _fetch_articles(limit):
        article = Article(
            id=raw["id"],
            title=raw["title"].strip(),
            url=raw["html_url"],
            markdown=article_to_markdown(raw["title"], raw["html_url"], raw["body"]),
        )
        path = output_dir / article.filename
        path.write_text(article.markdown, encoding="utf-8", newline="\n")
        articles.append(article)
    log.info("Scraped %d articles into %s", len(articles), output_dir)
    return articles


def _fetch_articles(limit: int) -> list[dict]:
    """Return the pinned articles plus the `limit` most recently updated ones."""
    with _create_session() as session:
        found = {}
        for article_id in PINNED_ARTICLE_IDS:
            raw = _get_json(session, f"{API_URL}/{article_id}.json")["article"]
            found[raw["id"]] = raw

        recent = 0
        url = f"{API_URL}.json?sort_by=updated_at&sort_order=desc&per_page={PAGE_SIZE}"
        while url and recent < limit:
            page = _get_json(session, url)
            published = [a for a in page["articles"] if a["body"] and not a["draft"]]
            for raw in published[: limit - recent]:
                found[raw["id"]] = raw
                recent += 1
            url = page["next_page"]
    return list(found.values())


def _create_session() -> requests.Session:
    retry = Retry(total=5, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def _get_json(session: requests.Session, url: str) -> dict:
    response = session.get(url, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()
