"""Record the outcome of a run and optionally publish it to a public Gist."""

import json
import logging
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import requests

from uploader import SyncResult

REPORT_FILE = Path("last_run.json")
TIMEOUT_SECONDS = 30

log = logging.getLogger(__name__)


def save_report(result: SyncResult) -> None:
    """Write last_run.json and, if configured, publish the same content."""
    summary = asdict(result)
    summary["chunks_estimated"] = summary.pop("chunks")
    finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    content = json.dumps({"finished_at": finished_at, **summary}, indent=2)
    REPORT_FILE.write_text(content + "\n", encoding="utf-8")

    token, gist_id = os.getenv("GIST_TOKEN"), os.getenv("GIST_ID")
    if token and gist_id:
        _publish(content, token, gist_id)


def _publish(content: str, token: str, gist_id: str) -> None:
    """Update the Gist, whose revisions keep the history of daily runs."""
    try:
        response = requests.patch(
            f"https://api.github.com/gists/{gist_id}",
            headers={"Authorization": f"Bearer {token}"},
            json={"files": {REPORT_FILE.name: {"content": content}}},
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        log.info("Published %s to the Gist", REPORT_FILE)
    except requests.RequestException as error:
        # The sync itself succeeded, so a reporting problem must not fail the job.
        log.warning("Could not publish the run report: %s", error)
