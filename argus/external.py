"""Сбор внешних данных: новости, курсы валют, фондовые индексы."""

import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .bybit_auth import load_env
from .domain import CurrencyRate, MacroObservation, MarketIndex, NewsItem
from .quality import source_profile


USER_AGENT = "ARGUS-Core/0.7.0"
CNBC_QUOTE_URL = (
    "https://quote.cnbc.com/quote-html-webservice/restQuote/"
    "symbolType/symbol"
)
EXCHANGE_RATE_URL = "https://open.er-api.com/v6/latest"
BYBIT_ANNOUNCEMENTS_URL = "https://api.bybit.com/v5/announcements/index"
FRED_OBSERVATIONS_URL = (
    "https://api.stlouisfed.org/fred/series/observations"
)
FRED_VINTAGE_DATES_URL = (
    "https://api.stlouisfed.org/fred/series/vintagedates"
)


def fetch_text(url: str, timeout: int = 12) -> str:

    request = Request(url, headers={"User-Agent": USER_AGENT})
    text = None

    for attempt in range(3):
        try:
            with urlopen(request, timeout=timeout) as response:
                text = response.read().decode("utf-8", errors="replace")
            break

        except HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise

            if attempt == 2:
                raise

        except (URLError, TimeoutError):
            if attempt == 2:
                raise

        time.sleep(2 ** attempt)

    if text is None:
        raise RuntimeError("Не удалось получить данные")

    return text


def fetch_json(url: str) -> dict:
    payload = json.loads(fetch_text(url))

    if not isinstance(payload, dict):
        raise RuntimeError("Некорректный JSON-ответ")

    return payload


def clean_text(value: str, limit: int = 500) -> str:
    text = re.sub(r"<[^>]+>", " ", value)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()

    if len(text) > limit:
        text = text[:limit].rstrip() + "…"

    return text


def parse_published(value: str, fallback_ms: int) -> int:
    if not value:
        return fallback_ms

    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            moment = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00")
            )
        except (TypeError, ValueError):
            return fallback_ms

    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)

    return int(moment.timestamp() * 1000)


class ExternalCollector:

    def fetch_news_feed(
        self,
        source: str,
        url: str,
        limit: int = 10,
        now_ms: int | None = None,
    ) -> list[NewsItem]:
        fetched_at_ms = now_ms if now_ms is not None else int(
            time.time() * 1000
        )

        return self.parse_rss(
            fetch_text(url),
            source,
            limit,
            fetched_at_ms,
        )

    @staticmethod
    def parse_rss(
        xml_text: str,
        source: str,
        limit: int,
        fetched_at_ms: int,
    ) -> list[NewsItem]:

        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as error:
            raise RuntimeError(f"Некорректный RSS: {error}") from error

        items = []
        source_type, reliability, verified = source_profile(source)
        nodes = root.findall(".//item")

        for node in nodes[:limit]:
            title = clean_text(node.findtext("title") or "", 300)
            link = (node.findtext("link") or "").strip()
            summary = clean_text(
                node.findtext("description")
                or node.findtext("{http://purl.org/dc/elements/1.1/}description")
                or ""
            )
            published = (
                node.findtext("pubDate")
                or node.findtext("{http://purl.org/dc/elements/1.1/}date")
                or ""
            )

            if not title:
                continue

            item = NewsItem(
                source=source,
                title=title,
                link=link,
                summary=summary,
                published_at_ms=parse_published(published, fetched_at_ms),
                fetched_at_ms=fetched_at_ms,
                source_type=source_type,
                source_reliability=reliability,
                verified=verified,
            )

            item.validate()
            items.append(item)

        if nodes:
            return items

        atom = "{http://www.w3.org/2005/Atom}"

        for node in root.findall(f".//{atom}entry")[:limit]:
            title = clean_text(node.findtext(f"{atom}title") or "", 300)

            if not title:
                continue

            link = ""
            for candidate in node.findall(f"{atom}link"):
                if candidate.get("rel", "alternate") == "alternate":
                    link = (candidate.get("href") or "").strip()
                    break
                if not link:
                    link = (candidate.get("href") or "").strip()

            summary = clean_text(
                node.findtext(f"{atom}summary")
                or node.findtext(f"{atom}content")
                or ""
            )
            published = (
                node.findtext(f"{atom}published")
                or node.findtext(f"{atom}updated")
                or ""
            )
            item = NewsItem(
                source=source,
                title=title,
                link=link,
                summary=summary,
                published_at_ms=parse_published(published, fetched_at_ms),
                fetched_at_ms=fetched_at_ms,
                source_type=source_type,
                source_reliability=reliability,
                verified=verified,
            )
            item.validate()
            items.append(item)

        return items

    def fetch_bybit_announcements(
        self,
        locale: str = "en-US",
        limit: int = 10,
        source: str = "bybit-announcements",
        now_ms: int | None = None,
    ) -> list[NewsItem]:
        fetched_at_ms = now_ms if now_ms is not None else int(
            time.time() * 1000
        )
        query = urlencode({"locale": locale, "limit": limit})
        payload = fetch_json(f"{BYBIT_ANNOUNCEMENTS_URL}?{query}")

        return self.parse_bybit_announcements(
            payload, source, limit, fetched_at_ms
        )

    @staticmethod
    def parse_bybit_announcements(
        payload: dict,
        source: str,
        limit: int,
        fetched_at_ms: int,
    ) -> list[NewsItem]:
        if payload.get("retCode") != 0:
            raise RuntimeError(
                "Ошибка объявлений Bybit: "
                f"{payload.get('retMsg', 'unknown')}"
            )

        result = payload.get("result")
        rows = result.get("list") if isinstance(result, dict) else None

        if not isinstance(rows, list):
            raise RuntimeError("Некорректный ответ объявлений Bybit")

        items = []
        source_type, reliability, verified = source_profile(source)

        for row in rows[:limit]:
            if not isinstance(row, dict):
                continue

            title = clean_text(str(row.get("title") or ""), 300)

            if not title:
                continue

            try:
                published = int(
                    row.get("publishTime")
                    or row.get("dateTimestamp")
                    or 0
                )
            except (TypeError, ValueError):
                published = 0

            if 0 < published < 10_000_000_000:
                published *= 1000

            if published <= 0:
                published = fetched_at_ms

            description = str(row.get("description") or "")
            item = NewsItem(
                source=source,
                title=title,
                link=str(row.get("url") or "").strip(),
                summary=clean_text(description or title),
                published_at_ms=published,
                fetched_at_ms=fetched_at_ms,
                source_type=source_type,
                source_reliability=reliability,
                verified=verified,
            )
            item.validate()
            items.append(item)

        return items

    @staticmethod
    def _fred_json(url: str, params: dict, api_key: str) -> dict:
        query = urlencode({
            **params,
            "api_key": api_key,
            "file_type": "json",
        })

        try:
            return fetch_json(f"{url}?{query}")
        except Exception as error:
            message = str(error).replace(api_key, "***")
            raise RuntimeError(f"Ошибка FRED: {message}") from None

    def fetch_fred_vintage_dates(
        self,
        series_id: str,
        api_key: str,
        realtime_start: str,
        realtime_end: str,
    ) -> list[str]:
        dates: list[str] = []
        offset = 0

        while True:
            payload = self._fred_json(
                FRED_VINTAGE_DATES_URL,
                {
                    "series_id": series_id,
                    "realtime_start": realtime_start,
                    "realtime_end": realtime_end,
                    "limit": 1000,
                    "offset": offset,
                    "sort_order": "asc",
                },
                api_key,
            )
            rows = payload.get("vintage_dates")

            if not isinstance(rows, list):
                raise RuntimeError(
                    f"Некорректные даты винтажей FRED: {series_id}"
                )

            batch = [
                str(row).strip()
                for row in rows
                if str(row).strip()
            ]
            dates.extend(batch)

            try:
                total = int(payload.get("count") or 0)
            except (TypeError, ValueError):
                total = 0

            if not batch or len(dates) >= total:
                return dates

            offset += len(batch)

    def fetch_fred_vintages(
        self,
        series_ids: list[str],
        observation_start: str = "2015-01-01",
        realtime_start: str = "1776-07-04",
        realtime_end: str = "9999-12-31",
        categories: dict[str, str] | None = None,
        api_key: str | None = None,
        env_path: str = ".env",
        now_ms: int | None = None,
        chunk_size: int = 1000,
    ) -> list[MacroObservation]:
        if api_key is None:
            api_key = (
                os.environ.get("FRED_API_KEY")
                or load_env(env_path, export=False).get("FRED_API_KEY", "")
            )

        if not api_key:
            raise RuntimeError("Не задан FRED_API_KEY")

        if chunk_size <= 0:
            raise ValueError("Размер окна винтажей должен быть положительным")

        fetched_at_ms = now_ms if now_ms is not None else int(
            time.time() * 1000
        )
        categories = categories or {}
        items: list[MacroObservation] = []
        vintage_start = realtime_start

        if observation_start and observation_start > vintage_start:
            vintage_start = observation_start

        for series_id in series_ids:
            vintage_dates = self.fetch_fred_vintage_dates(
                series_id, api_key, vintage_start, realtime_end
            )

            for index in range(0, len(vintage_dates), chunk_size):
                chunk = vintage_dates[index:index + chunk_size]
                window_start = chunk[0]

                if index + chunk_size < len(vintage_dates):
                    next_start = date.fromisoformat(
                        vintage_dates[index + chunk_size]
                    )
                    window_end = (
                        next_start - timedelta(days=1)
                    ).isoformat()
                else:
                    window_end = realtime_end

                payload = self._fred_json(
                    FRED_OBSERVATIONS_URL,
                    {
                        "series_id": series_id,
                        "observation_start": observation_start,
                        "realtime_start": window_start,
                        "realtime_end": window_end,
                        "limit": 100_000,
                        "sort_order": "asc",
                    },
                    api_key,
                )
                items.extend(self.parse_fred_vintages(
                    payload,
                    series_id,
                    fetched_at_ms,
                    categories.get(series_id, "macro"),
                ))

        return items

    @staticmethod
    def parse_fred_vintages(
        payload: dict,
        series_id: str,
        fetched_at_ms: int,
        category: str = "macro",
    ) -> list[MacroObservation]:
        rows = payload.get("observations")

        if not isinstance(rows, list):
            raise RuntimeError("Некорректный ответ FRED")

        items = []

        for row in rows:
            if not isinstance(row, dict):
                continue

            date = str(row.get("date") or "").strip()
            realtime_start = str(row.get("realtime_start") or "").strip()
            realtime_end = str(row.get("realtime_end") or "").strip()
            raw_value = str(row.get("value") or "").strip()

            if (
                not date
                or not realtime_start
                or not realtime_end
                or not raw_value
                or raw_value == "."
            ):
                continue

            try:
                value = Decimal(raw_value)
                occurred = int(
                    datetime.strptime(date, "%Y-%m-%d")
                    .replace(tzinfo=UTC)
                    .timestamp() * 1000
                )
                available = int(
                    datetime.strptime(realtime_start, "%Y-%m-%d")
                    .replace(tzinfo=UTC)
                    .timestamp() * 1000
                )
            except (ValueError, ArithmeticError):
                continue

            item = MacroObservation(
                series_id=series_id,
                category=category,
                observation_date=date,
                realtime_start=realtime_start,
                realtime_end=realtime_end,
                value=value,
                source="fred",
                occurred_at_ms=occurred,
                published_at_ms=available,
                received_at_ms=fetched_at_ms,
                available_at_ms=available,
            )
            item.validate()
            items.append(item)

        return items

    def fetch_currencies(
        self,
        base: str,
        quotes: list[str],
    ) -> list[CurrencyRate]:
        payload = fetch_json(f"{EXCHANGE_RATE_URL}/{base}")
        received_at_ms = int(time.time() * 1000)

        return self.parse_currencies(
            payload, base, quotes, received_at_ms=received_at_ms
        )

    @staticmethod
    def parse_currencies(
        payload: dict,
        base: str,
        quotes: list[str],
        received_at_ms: int | None = None,
    ) -> list[CurrencyRate]:

        if payload.get("result") != "success":
            raise RuntimeError(
                f"Ошибка курсов валют: {payload.get('error-type', 'unknown')}"
            )

        rates = payload.get("rates")

        if not isinstance(rates, dict):
            raise RuntimeError("Некорректный ответ курсов валют")

        timestamp = int(payload.get("time_last_update_unix", 0)) * 1000
        missing = [quote for quote in quotes if quote not in rates]

        if missing:
            raise ValueError(
                f"Нет курсов для: {', '.join(missing)}"
            )

        result = []

        for quote in quotes:
            item = CurrencyRate(
                base=base,
                quote=quote,
                rate=Decimal(str(rates[quote])),
                source="open.er-api.com",
                timestamp_ms=timestamp,
                received_at_ms=(
                    timestamp if received_at_ms is None else received_at_ms
                ),
            )

            item.validate()
            result.append(item)

        return result

    def fetch_index(
        self,
        symbol: str,
        now_ms: int | None = None,
    ) -> MarketIndex:
        query = urlencode({
            "symbols": symbol,
            "requestMethod": "itv",
            "noform": 1,
            "partnerId": 2,
            "fund": 1,
            "exthrs": 1,
            "output": "json",
        })

        payload = fetch_json(f"{CNBC_QUOTE_URL}?{query}")
        fetched_at_ms = now_ms if now_ms is not None else int(
            time.time() * 1000
        )

        return self.parse_cnbc(payload, symbol, fetched_at_ms)

    @staticmethod
    def parse_cnbc(
        payload: dict,
        symbol: str,
        fetched_at_ms: int,
    ) -> MarketIndex:

        quotes = (
            payload
            .get("FormattedQuoteResult", {})
            .get("FormattedQuote", [])
        )

        if not quotes:
            raise RuntimeError(f"Нет котировки для {symbol}")

        quote = quotes[0]
        last = str(quote.get("last") or "").replace(",", "")
        change = str(quote.get("change_pct") or "").replace("%", "")
        as_of = str(quote.get("last_time") or "").strip()

        if not last or not change:
            raise RuntimeError(f"Неполная котировка для {symbol}")

        try:
            parsed_date = datetime.strptime(as_of, "%Y-%m-%d")
            timestamp_ms = int(
                parsed_date.replace(tzinfo=UTC).timestamp() * 1000
            )
        except ValueError:
            timestamp_ms = fetched_at_ms

        item = MarketIndex(
            symbol=symbol,
            name=str(quote.get("name") or symbol),
            price=Decimal(last),
            change_percent=float(change),
            source="cnbc",
            as_of=as_of,
            timestamp_ms=timestamp_ms,
            received_at_ms=fetched_at_ms,
        )

        item.validate()
        return item
