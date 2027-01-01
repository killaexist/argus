"""Проверки качества данных, метаданные источников и кластеры новостей."""

import hashlib
import re

from .domain import Candle, NewsItem


SOURCE_RELIABILITY_LEVELS = ("high", "medium", "low", "unknown")
SOURCE_PROFILES = {
    "sec": ("regulator", "high", True),
    "cftc": ("regulator", "high", True),
    "federalreserve": ("regulator", "high", True),
    "bybit-announcements": ("exchange", "high", True),
    "news.bitcoin.com": ("media", "medium", False),
    "ambcrypto": ("media", "medium", False),
}
DEFAULT_SOURCE_PROFILE = ("unknown", "low", False)


def source_profile(source: str) -> tuple[str, str, bool]:
    return SOURCE_PROFILES.get(source, DEFAULT_SOURCE_PROFILE)


def normalize_title(title: str) -> str:
    text = title.lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def cluster_key_for(title: str, link: str = "") -> str:
    base = normalize_title(title) or link.strip().lower()

    if not base:
        base = "empty"

    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def cluster_news(items: list[NewsItem]) -> list[dict]:
    groups: dict[str, list[NewsItem]] = {}

    for item in items:
        key = cluster_key_for(item.title, item.link)
        groups.setdefault(key, []).append(item)

    clusters = []

    for key, group in groups.items():
        first = min(group, key=lambda item: (item.published_at_ms, item.source))
        sources = sorted({item.source for item in group})
        clusters.append({
            "cluster_key": key,
            "title": first.title,
            "article_count": len(group),
            "source_count": len(sources),
            "sources": sources,
            "confirmation_count": 1,
            "verified": any(item.verified for item in group),
            "first_published_at_ms": min(
                item.published_at_ms for item in group
            ),
            "last_published_at_ms": max(
                item.published_at_ms for item in group
            ),
        })

    clusters.sort(
        key=lambda item: (item["last_published_at_ms"], item["cluster_key"]),
        reverse=True,
    )
    return clusters


def find_gaps(timestamps_ms: list[int], step_ms: int) -> list[dict]:
    if step_ms <= 0:
        raise ValueError("Шаг должен быть положительным")

    stamps = sorted(set(timestamps_ms))
    gaps = []

    for previous, current in zip(stamps, stamps[1:], strict=False):
        if current - previous <= step_ms:
            continue

        missing = max(0, (current - previous) // step_ms - 1)
        gaps.append({
            "from_ms": previous + step_ms,
            "to_ms": current - step_ms,
            "missing": missing,
        })

    return gaps


def find_candle_gaps(
    candles: list[Candle], interval_minutes: int
) -> list[dict]:
    step_ms = interval_minutes * 60_000
    return find_gaps([candle.timestamp_ms for candle in candles], step_ms)


def find_price_outliers(
    candles: list[Candle], threshold_percent: float = 20.0
) -> list[dict]:
    if threshold_percent <= 0:
        raise ValueError("Порог выброса должен быть положительным")

    outliers = []

    for previous, current in zip(candles, candles[1:], strict=False):
        if previous.close <= 0:
            continue

        change = float(
            (current.close - previous.close) / previous.close * 100
        )

        if abs(change) > threshold_percent:
            outliers.append({
                "symbol": current.symbol,
                "timestamp_ms": current.timestamp_ms,
                "change_percent": round(change, 4),
            })

    return outliers


def freshness(
    latest_ms: int | None, now_ms: int, max_age_ms: int
) -> dict:
    if latest_ms is None:
        return {
            "latest_ms": None,
            "age_ms": None,
            "max_age_ms": max_age_ms,
            "stale": True,
        }

    age_ms = max(0, now_ms - latest_ms)
    return {
        "latest_ms": latest_ms,
        "age_ms": age_ms,
        "max_age_ms": max_age_ms,
        "stale": age_ms > max_age_ms,
    }


def build_quality_report(repo, config: dict, now_ms: int) -> dict:
    quality_config = config.get("quality", {})
    outlier_percent = float(quality_config.get("outlier_percent", 20.0))
    stale_intervals = float(
        quality_config.get("stale_after_intervals", 3)
    )
    stream_stale_ms = int(
        float(quality_config.get("stream_stale_after_seconds", 120)) * 1000
    )
    candle_limit = int(config.get("candle_limit", 200))
    base_interval = int(config.get("interval_minutes", 5))
    intervals = sorted(
        {base_interval}
        | {int(value) for value in config.get("timeframes", [])}
    )

    gaps = []
    outliers = []
    stale = []
    markets = config.get("markets", {})
    streams = []
    candle_status = []

    for category, symbols in markets.items():
        for symbol in symbols:
            for interval in intervals:
                candles = repo.load(
                    symbol, interval, candle_limit, category
                )

                if not candles:
                    stale.append({
                        "category": category,
                        "symbol": symbol,
                        "interval": interval,
                        "reason": "no_data",
                    })
                    continue

                for gap in find_candle_gaps(candles, interval):
                    gaps.append({
                        "category": category,
                        "symbol": symbol,
                        "interval": interval,
                        **gap,
                    })

                for outlier in find_price_outliers(
                    candles, outlier_percent
                ):
                    outliers.append({
                        "category": category,
                        "interval": interval,
                        **outlier,
                    })

                latest_close_ms = (
                    candles[-1].timestamp_ms + interval * 60_000
                )
                max_age_ms = int(
                    interval * 60_000 * stale_intervals
                )
                status = freshness(
                    latest_close_ms, now_ms, max_age_ms
                )
                candle_status.append({
                    "category": category,
                    "symbol": symbol,
                    "interval": interval,
                    **status,
                })

                if status["stale"]:
                    stale.append({
                        "category": category,
                        "symbol": symbol,
                        "interval": interval,
                        **status,
                    })

    for symbol in markets.get("spot", []):
        tickers = repo.load_tickers(symbol, 1)
        events = repo.load_orderbook_events(symbol, 1)
        sources = {
            "trades": repo.latest_trade_timestamp(symbol),
            "orderbook": events[-1].timestamp_ms if events else None,
            "tickers": tickers[-1].timestamp_ms if tickers else None,
        }
        stream_status = {"symbol": symbol}

        for name, latest_ms in sources.items():
            status = freshness(latest_ms, now_ms, stream_stale_ms)
            stream_status[name] = status

            if status["stale"]:
                stale.append({
                    "category": "stream",
                    "symbol": symbol,
                    "source": name,
                    **status,
                })

        streams.append(stream_status)

    articles = repo.count_news()
    repo.rebuild_news_clusters()
    clusters = repo.count_news_clusters()
    verified_news = sum(
        1 for item in repo.load_news(1000) if item.verified
    )
    news_sources = config.get("news", {}).get("feeds", [])
    sources_report = []

    for feed in news_sources:
        source = str(feed.get("source", ""))
        source_type, reliability, verified = source_profile(source)
        sources_report.append({
            "source": source,
            "source_type": source_type,
            "source_reliability": reliability,
            "verified": verified,
        })

    announcements = config.get("news", {}).get(
        "bybit_announcements", {}
    )

    if announcements.get("enabled"):
        source = str(announcements.get(
            "source", "bybit-announcements"
        ))
        source_type, reliability, verified = source_profile(source)
        sources_report.append({
            "source": source,
            "source_type": source_type,
            "source_reliability": reliability,
            "verified": verified,
        })

    if config.get("macro", {}).get("enabled"):
        sources_report.append({
            "source": "fred",
            "source_type": "macro",
            "source_reliability": "high",
            "verified": True,
        })

    macro_status = []
    macro_config = config.get("macro", {})

    if macro_config.get("enabled"):
        for entry in macro_config.get("series", []):
            if not isinstance(entry, dict) or not entry.get("id"):
                continue

            series_id = str(entry["id"]).strip()
            macro_status.append({
                "series_id": series_id,
                "category": str(entry.get("category", "macro")),
                "latest_available_at_ms": repo.latest_macro_timestamp(
                    series_id
                ),
            })

    collectors = {
        "candles": candle_status,
        "streams": streams,
        "news": {
            "latest_published_at_ms": repo.latest_news_timestamp(),
        },
        "macro": macro_status,
    }

    return {
        "generated_at_ms": now_ms,
        "gaps": gaps,
        "outliers": outliers,
        "stale": stale,
        "streams": streams,
        "collectors": collectors,
        "news": {
            "articles": articles,
            "clusters": clusters,
            "reprints_collapsed": max(0, articles - clusters),
            "verified_articles": verified_news,
        },
        "sources": sources_report,
    }
