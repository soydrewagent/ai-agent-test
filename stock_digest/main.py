import json
import logging
from collections import defaultdict
from datetime import datetime, timezone

from fetcher import fetch_all
from deduplicator import deduplicate
from summarizer import summarize
from emailer import build_html, send_digest

logging.basicConfig(
    filename="digest.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
# Also print to console so you can watch when running manually
console = logging.StreamHandler()
console.setLevel(logging.INFO)
console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
logging.getLogger().addHandler(console)

logger = logging.getLogger(__name__)


def main():
    with open("config.json", encoding="utf-8") as f:
        config = json.load(f)

    logger.info("=== Stock Digest starting ===")

    raw_articles = fetch_all(config)
    logger.info(f"Fetched {len(raw_articles)} raw articles")

    articles = deduplicate(raw_articles)
    logger.info(f"{len(articles)} articles after deduplication")

    by_ticker = defaultdict(list)
    for a in articles:
        by_ticker[a["ticker"]].append(a)

    ai_html = summarize(config, by_ticker)
    logger.info("Claude summarization complete")

    html_body = build_html(ai_html, by_ticker, {
        "date": datetime.now(timezone.utc),
        "total_articles": len(articles),
        "sources": ["NewsAPI", "Alpha Vantage", "Yahoo Finance", "Bloomberg"],
    })

    send_digest(config, html_body)
    logger.info("=== Digest email sent successfully ===")


if __name__ == "__main__":
    main()
