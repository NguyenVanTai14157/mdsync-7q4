"""Daily job: scrape the help center and upload new or changed articles."""

import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from report import save_report
from scraper import scrape
from uploader import create_client, sync

ARTICLES_DIR = Path("articles")
DEFAULT_ARTICLE_LIMIT = 50

log = logging.getLogger("main")


def main() -> int:
    """Run one sync and return the process exit code."""
    load_dotenv()
    # Railway shows everything written to stderr as an error, so log to stdout.
    logging.basicConfig(
        stream=sys.stdout,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    logging.getLogger("httpx2").setLevel(logging.WARNING)

    api_key = os.getenv("API_KEY")
    if not api_key:
        log.error("API_KEY is not set (see .env.sample)")
        return 1

    articles = scrape(
        limit=int(os.getenv("ARTICLE_LIMIT") or DEFAULT_ARTICLE_LIMIT),
        output_dir=ARTICLES_DIR,
    )
    result = sync(create_client(api_key), articles)
    log.info(
        "Done: added=%d updated=%d skipped=%d failed=%d | embedded files=%d chunks=%d (estimated)",
        result.added,
        result.updated,
        result.skipped,
        result.failed,
        result.added + result.updated,
        result.chunks,
    )
    save_report(result)
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main())
