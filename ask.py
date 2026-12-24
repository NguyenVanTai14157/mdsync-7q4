"""Ask OptiBot a question from the command line.

Usage: python ask.py "How do I add a YouTube video?"
"""

import os
import sys

from dotenv import load_dotenv

from uploader import create_client, find_store

# Fast on the free tier; larger models such as gemini-helium often time out there.
# At lower thinking levels this model ignores the "Article URL:" citation format.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
THINKING_LEVEL = "high"
DEFAULT_QUESTION = "How do I add a YouTube video?"
SYSTEM_PROMPT = """\
You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""


def main() -> int:
    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")
    api_key = os.getenv("API_KEY")
    if not api_key:
        print("API_KEY is not set (see .env.sample)", file=sys.stderr)
        return 1
    client = create_client(api_key)
    store = find_store(client)
    if store is None:
        print("No File Search store found. Run main.py first.", file=sys.stderr)
        return 1

    question = " ".join(sys.argv[1:]) or DEFAULT_QUESTION
    interaction = client.interactions.create(
        model=os.getenv("MODEL") or DEFAULT_MODEL,
        system_instruction=SYSTEM_PROMPT,
        input=question,
        tools=[{"type": "file_search", "file_search_store_names": [store]}],
        generation_config={"thinking_level": THINKING_LEVEL},
    )
    print(f"Q: {question}\n")
    print(interaction.output_text)
    print("\nCited by File Search:")
    for url in _cited_urls(interaction):
        print(f"- {url}")
    return 0


def _cited_urls(interaction) -> list[str]:
    """Return the article URLs stored as metadata on the cited documents."""
    urls = []
    for step in interaction.steps:
        if step.type != "model_output":
            continue
        for block in step.content or []:
            for citation in getattr(block, "annotations", None) or []:
                metadata = getattr(citation, "custom_metadata", None) or {}
                urls.append(metadata.get("article_url"))
    return [url for url in dict.fromkeys(urls) if url]


if __name__ == "__main__":
    sys.exit(main())
