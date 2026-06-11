import re
import time
import logging
import requests
import feedparser
from datetime import datetime, timezone, timedelta
from dateutil import parser as dateutil_parser

logger = logging.getLogger(__name__)


def _now_utc():
    return datetime.now(timezone.utc)


def _parse_dt(value):
    """Parse any date string or struct_time to UTC-aware datetime."""
    if value is None:
        return _now_utc()
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if hasattr(value, "tm_year"):
        # feedparser struct_time (always UTC)
        return datetime(*value[:6], tzinfo=timezone.utc)
    try:
        dt = dateutil_parser.parse(str(value))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return _now_utc()


def _is_fresh(published_at, lookback_hours):
    cutoff = _now_utc() - timedelta(hours=lookback_hours)
    return published_at >= cutoff


def _assign_tickers(text, watchlist):
    """Return list of tickers found in text; empty list if none."""
    found = []
    for ticker in watchlist:
        if re.search(rf"\b{re.escape(ticker)}\b", text, re.IGNORECASE):
            found.append(ticker)
    return found


def _article(ticker, title, url, source, published_at, description):
    return {
        "ticker": ticker,
        "title": title.strip(),
        "url": url.strip(),
        "source": source,
        "published_at": published_at,
        "description": (description or "").strip(),
    }


def fetch_newsapi(config):
    articles = []
    try:
        watchlist = config["watchlist"]
        lookback = config["lookback_hours"]
        api_key = config["api_keys"]["newsapi"]
        cutoff = (_now_utc() - timedelta(hours=lookback)).strftime("%Y-%m-%dT%H:%M:%S")
        query = " OR ".join(watchlist)
        resp = requests.get(
            "https://newsapi.org/v2/everything",
            params={
                "q": query,
                "language": "en",
                "sortBy": "publishedAt",
                "from": cutoff,
                "pageSize": 100,
                "apiKey": api_key,
            },
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("articles", []):
            pub = _parse_dt(item.get("publishedAt"))
            if not _is_fresh(pub, lookback):
                continue
            text = f"{item.get('title', '')} {item.get('description', '')}"
            tickers = _assign_tickers(text, watchlist) or ["MARKET"]
            for ticker in tickers:
                articles.append(_article(
                    ticker,
                    item.get("title", ""),
                    item.get("url", ""),
                    "NewsAPI",
                    pub,
                    item.get("description", ""),
                ))
        logger.info(f"NewsAPI: {len(articles)} articles")
    except Exception as e:
        logger.warning(f"NewsAPI fetch failed: {e}")
    return articles


def fetch_alpha_vantage(config):
    articles = []
    try:
        watchlist = config["watchlist"]
        lookback = config["lookback_hours"]
        api_key = config["api_keys"]["alpha_vantage"]
        time_from = (_now_utc() - timedelta(hours=lookback)).strftime("%Y%m%dT%H%M")
        resp = requests.get(
            "https://www.alphavantage.co/query",
            params={
                "function": "NEWS_SENTIMENT",
                "tickers": ",".join(watchlist),
                "time_from": time_from,
                "limit": 50,
                "apikey": api_key,
            },
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("feed", []):
            pub = _parse_dt(item.get("time_published"))
            if not _is_fresh(pub, lookback):
                continue
            ticker_sentiments = item.get("ticker_sentiment", [])
            tickers = [ts["ticker"] for ts in ticker_sentiments if ts.get("ticker") in watchlist]
            if not tickers:
                tickers = ["MARKET"]
            for ticker in tickers:
                articles.append(_article(
                    ticker,
                    item.get("title", ""),
                    item.get("url", ""),
                    "AlphaVantage",
                    pub,
                    item.get("summary", ""),
                ))
        logger.info(f"Alpha Vantage: {len(articles)} articles")
    except Exception as e:
        logger.warning(f"Alpha Vantage fetch failed: {e}")
    return articles


def fetch_yahoo_rss(config):
    articles = []
    watchlist = config["watchlist"]
    lookback = config["lookback_hours"]
    for ticker in watchlist:
        try:
            url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US"
            feed = feedparser.parse(url)
            count = 0
            for entry in feed.entries:
                pub = _parse_dt(entry.get("published_parsed") or entry.get("updated_parsed"))
                if not _is_fresh(pub, lookback):
                    continue
                articles.append(_article(
                    ticker,
                    entry.get("title", ""),
                    entry.get("link", ""),
                    "Yahoo",
                    pub,
                    entry.get("summary", ""),
                ))
                count += 1
            logger.info(f"Yahoo RSS {ticker}: {count} articles")
            time.sleep(0.5)
        except Exception as e:
            logger.warning(f"Yahoo RSS {ticker} failed: {e}")
    return articles


def fetch_bloomberg_rss(config):
    articles = []
    watchlist = config["watchlist"]
    lookback = config["lookback_hours"]
    feeds = [
        "https://feeds.bloomberg.com/markets/news.rss",
        "https://feeds.bloomberg.com/technology/news.rss",
    ]
    headers = {"User-Agent": "Mozilla/5.0"}
    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url, request_headers=headers)
            if feed.bozo and not feed.entries:
                logger.warning(f"Bloomberg RSS {feed_url} returned no entries")
                continue
            count = 0
            for entry in feed.entries:
                pub = _parse_dt(entry.get("published_parsed") or entry.get("updated_parsed"))
                if not _is_fresh(pub, lookback):
                    continue
                title = entry.get("title", "")
                tickers = _assign_tickers(title, watchlist)
                # always add to MARKET, and also to any matched tickers
                seen = set()
                for ticker in (["MARKET"] + tickers):
                    if ticker not in seen:
                        seen.add(ticker)
                        articles.append(_article(
                            ticker,
                            title,
                            entry.get("link", ""),
                            "Bloomberg",
                            pub,
                            entry.get("summary", ""),
                        ))
                count += 1
            logger.info(f"Bloomberg RSS {feed_url}: {count} entries")
        except Exception as e:
            logger.warning(f"Bloomberg RSS {feed_url} failed: {e}")
    return articles


def fetch_all(config):
    articles = []
    sources = config.get("sources", {})
    if sources.get("newsapi_enabled", True):
        articles += fetch_newsapi(config)
    if sources.get("alpha_vantage_enabled", True):
        articles += fetch_alpha_vantage(config)
    if sources.get("yahoo_rss_enabled", True):
        articles += fetch_yahoo_rss(config)
    if sources.get("bloomberg_rss_enabled", True):
        articles += fetch_bloomberg_rss(config)
    return articles
