"""RSS news collector with VADER sentiment."""
from __future__ import annotations

import logging
import time

import feedparser
import requests
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from ..config.settings import Settings
from ..core.exceptions import CollectorError
from ..core.result import Err, Result
from ..core.types import NewsSentiment
from ..http.client import HttpClient
from ..observability.metrics import MetricsRegistry
from .base import AbstractCollector

log = logging.getLogger(__name__)

RSS_FEEDS = [
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("Decrypt", "https://decrypt.co/feed"),
    ("TheBlock", "https://www.theblock.co/rss.xml"),
    ("BitcoinMagazine", "https://bitcoinmagazine.com/.rss/full/"),
]

SYMBOL_KEYWORDS: dict[str, list[str]] = {
    "BTCUSDT": ["bitcoin", "btc"],
    "ETHUSDT": ["ethereum", "eth", "ether"],
    "SOLUSDT": ["solana", "sol"],
    "BNBUSDT": ["binance", "bnb"],
    "XRPUSDT": ["xrp", "ripple"],
    "ADAUSDT": ["cardano", "ada"],
    "AVAXUSDT": ["avalanche", "avax"],
    "DOGEUSDT": ["dogecoin", "doge"],
    "DOTUSDT": ["polkadot", "dot"],
    "LINKUSDT": ["chainlink", "link"],
}

GLOBAL_KEYWORDS = [
    "crypto",
    "cryptocurrency",
    "blockchain",
    "defi",
    "market",
    "sec",
    "regulation",
    "fed",
    "inflation",
    "etf",
    "stablecoin",
]

_analyzer = SentimentIntensityAnalyzer()


class NewsCollector(AbstractCollector[NewsSentiment]):
    """RSS news collector using VADER sentiment."""

    name = "news_rss"

    def __init__(self, settings: Settings, http: HttpClient, metrics: MetricsRegistry | None = None) -> None:
        super().__init__(settings, http, metrics)

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[NewsSentiment], CollectorError]:
        window_minutes = max(1, int((end_ms - start_ms) / 60_000))
        res = self.fetch_batch([symbol], window_minutes)
        if isinstance(res, Err):
            return res
        return self._ok(res.value)

    def fetch_batch(self, symbols: list[str], window_minutes: int) -> Result[list[NewsSentiment], CollectorError]:
        now_ts = time.time()
        since_ts = now_ts - window_minutes * 60

        all_entries: list[dict] = []
        any_feed_ok = False

        for source_name, feed_url in RSS_FEEDS:
            try:
                entries = _parse_feed_entries(feed_url, source_name, since_ts)
                all_entries.extend(entries)
                any_feed_ok = True
            except Exception as exc:  # noqa: BLE001
                log.warning("RSS [%s]: unexpected error: %s", source_name, exc)

        if not any_feed_ok:
            results = [self._empty_result(symbol, fetch_ok=False) for symbol in symbols]
            return self._ok(results)

        if not all_entries:
            results = [self._empty_result(symbol, fetch_ok=True) for symbol in symbols]
            return self._ok(results)

        results: list[NewsSentiment] = []
        for symbol in symbols:
            keywords = SYMBOL_KEYWORDS.get(symbol, [])
            relevant = [
                e
                for e in all_entries
                if _is_relevant(e["title"], keywords) or _is_relevant(e["title"], GLOBAL_KEYWORDS)
            ]

            if not relevant:
                results.append(self._empty_result(symbol, fetch_ok=True))
                continue

            scores = [_score_text(e["title"], e["summary"]) for e in relevant]
            pos = sum(1 for s in scores if s > 0.05)
            neg = sum(1 for s in scores if s < -0.05)
            avg = round(sum(scores) / len(scores), 4)

            results.append(
                NewsSentiment(
                    symbol=symbol,
                    ts_ms=int(now_ts * 1000),
                    sentiment_avg=avg,
                    sentiment_pos=pos,
                    sentiment_neg=neg,
                    news_count=len(relevant),
                    fetch_ok=True,
                )
            )

        return self._ok(results)

    def _empty_result(self, symbol: str, *, fetch_ok: bool) -> NewsSentiment:
        if fetch_ok:
            return NewsSentiment(
                symbol=symbol,
                ts_ms=int(time.time() * 1000),
                sentiment_avg=None,
                sentiment_pos=0,
                sentiment_neg=0,
                news_count=0,
                fetch_ok=True,
            )
        return NewsSentiment(
            symbol=symbol,
            ts_ms=int(time.time() * 1000),
            sentiment_avg=None,
            sentiment_pos=None,
            sentiment_neg=None,
            news_count=None,
            fetch_ok=False,
        )


def _parse_feed_entries(feed_url: str, source_name: str, since_ts: float) -> list[dict]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
    }
    resp = requests.get(feed_url, headers=headers, timeout=15)
    if resp.status_code != 200:
        log.warning("RSS [%s]: HTTP %d", source_name, resp.status_code)
        return []

    feed = feedparser.parse(resp.text)
    if feed.bozo and not feed.entries:
        log.warning("RSS [%s]: malformed feed", source_name)
        return []

    entries = []
    for entry in feed.entries:
        published = None
        if hasattr(entry, "published_parsed") and entry.published_parsed:
            published = time.mktime(entry.published_parsed)
        elif hasattr(entry, "updated_parsed") and entry.updated_parsed:
            published = time.mktime(entry.updated_parsed)

        if published is None or published >= since_ts:
            title = getattr(entry, "title", "") or ""
            summary = getattr(entry, "summary", "") or ""
            entries.append(
                {
                    "source": source_name,
                    "title": title.strip(),
                    "summary": summary.strip()[:200],
                    "published": published,
                }
            )
    return entries


def _is_relevant(title: str, keywords: list[str]) -> bool:
    title_lower = title.lower()
    return any(kw in title_lower for kw in keywords)


def _score_text(title: str, summary: str) -> float:
    title_score = _analyzer.polarity_scores(title)["compound"] if title else 0.0
    summary_score = _analyzer.polarity_scores(summary)["compound"] if summary else 0.0
    if title and summary:
        return round(title_score * 0.6 + summary_score * 0.4, 4)
    return round(title_score or summary_score, 4)


def fetch_news_sentiment(symbols: list[str], window_minutes: int = 15) -> dict[str, dict]:
    """Compatibility wrapper returning the legacy dict format."""

    settings = Settings()
    settings.ensure_paths()
    collector = NewsCollector(settings, HttpClient(settings))
    res = collector.fetch_batch(symbols, window_minutes)
    if isinstance(res, Err):
        return {s: {"news_sentiment_avg": None, "news_sentiment_pos": None, "news_sentiment_neg": None, "news_count": None} for s in symbols}

    results: dict[str, dict] = {}
    for item in res.value:
        results[item.symbol] = {
            "news_sentiment_avg": item.sentiment_avg,
            "news_sentiment_pos": item.sentiment_pos,
            "news_sentiment_neg": item.sentiment_neg,
            "news_count": item.news_count,
        }
    for symbol in symbols:
        results.setdefault(symbol, {"news_sentiment_avg": None, "news_sentiment_pos": None, "news_sentiment_neg": None, "news_count": None})
    return results
