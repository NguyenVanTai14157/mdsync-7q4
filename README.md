# mdsync

A small support-bot pipeline. Once a day it scrapes a vendor's help-center articles,
converts them to clean Markdown and uploads **only what changed** to a Gemini File
Search store, which the assistant uses to answer questions with cited article URLs.

## Setup

Requires Python 3.12 and a free [Gemini API key](https://aistudio.google.com/apikey).

```bash
pip install -r requirements.txt      # requirements-dev.txt also installs pytest
cp .env.sample .env                  # then set API_KEY in .env
```

## Run locally

```bash
python main.py                                 # scrape + upload the delta, then exit
python ask.py "How do I add a YouTube video?"  # ask the assistant
pytest                                         # run the tests

docker build -t main.py .                      # same job in Docker, exits 0
docker run -e API_KEY=... main.py
```

## How it works

- **Scrape** (`scraper.py`, `converter.py`): reads the 50 most recently updated articles
  (`ARTICLE_LIMIT`) plus the YouTube guide from the Zendesk API. Headings, links, tables
  and code blocks are kept; the related-articles menu and promotional sign-off are removed.
- **Delta** (`uploader.py`): each document stores its article ID and a SHA-256 content hash
  as metadata. New articles are added, changed ones replaced and the rest skipped, so the
  job needs no local state. A new version is uploaded before the old one is deleted.
- **Chunking**: 400 tokens with a 50-token overlap. A how-to section usually fits in one
  chunk, and the overlap connects steps that are split. The article URL is repeated under
  each section heading so that chunks can be cited. The API does not return chunk counts,
  so the logged number is an estimate (4 characters per token).

## Daily job

Railway builds the `Dockerfile` and runs it every day at 01:00 UTC (`railway.json`).
Each run logs `added`, `updated` and `skipped`. **Last run:** _link added after deployment_

## Sample answer

The screenshot shows `ask.py`, which uses the required system prompt verbatim.

![OptiBot explaining how to add a YouTube video, with the article URL](docs/screenshot.png)

## Limitations

- Only the most recent articles are indexed. Raise `ARTICLE_LIMIT` to cover all of them.
- Articles deleted from the help center are not removed from the store.
