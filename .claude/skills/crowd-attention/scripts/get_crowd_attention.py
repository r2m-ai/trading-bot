#!/usr/bin/env python3
"""
Crowd mentions and mood for a short list of US stocks, from the AssetFeed API.

Prints a Markdown table. It reads data only: no scores, weights or orders are
touched.

    python get_crowd_attention.py --tickers AAPL,NVDA,MSFT
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

BASE_URL = "https://api.assetfeed.com/api/v2"
KEY_NAME = "ASSETFEED_API_KEY"
ENV_FILE = Path(__file__).resolve().parents[4] / ".env"
DEFAULT_DAYS = 7
DAY_CHOICES = [3, 7, 14, 30, 90, 180, 365]
DEFAULT_TICKERS = ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN",
                   "META", "AVGO", "TSLA", "AMD", "CRM"]


class ApiStop(Exception):
    """The API cannot be used; further requests would fail the same way."""


def get_api_key():
    """Read the key from the environment, then from the repository's .env."""
    key = os.environ.get(KEY_NAME, "").strip()
    if key or not ENV_FILE.exists():
        return key
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() == KEY_NAME:
            return value.strip().strip("\"'")
    return ""


def refusal(error):
    """Explain an HTTP error in words, with the reason the API sent if any."""
    text = {
        401: "AssetFeed rejected the API key",
        402: "The AssetFeed usage limit is used up",
        403: "AssetFeed refused the request",
        429: "The AssetFeed usage limit is used up, or requests came too fast",
    }.get(error.code, "AssetFeed request failed")
    try:
        reason = json.loads(error.read().decode("utf-8"))["error"]["message"]
    except (OSError, ValueError, KeyError, TypeError):
        reason = ""
    return f"{text} (HTTP {error.code})" + (f": {reason}" if reason else "")


def api_get(endpoint, params, api_key):
    """Return the `data` object, or None when there is no data for the asset."""
    request = urllib.request.Request(
        f"{BASE_URL}/{endpoint}?{urllib.parse.urlencode(params)}",
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json",
                 "User-Agent": "crowd-attention-skill"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (404, 422):
            return None
        raise ApiStop(refusal(e)) from None
    except (OSError, ValueError) as e:
        raise ApiStop(f"AssetFeed request failed: {e}") from None
    if not body.get("success"):
        raise ApiStop("AssetFeed request failed: unsuccessful response")
    return body["data"]


def chart_series(ticker, kind, days, api_key):
    """Daily values as {date: value}. A value of None means no reading that day."""
    data = api_get("get_chart_data", {"class": "stock", "identifier": ticker,
                                      "kind": kind, "days": days}, api_key)
    return {point["date"]: point["value"] for point in data["series"]} if data else {}


def stock_row(ticker, days, api_key):
    mentions = chart_series(ticker, "mentions", days, api_key)
    mood = chart_series(ticker, "index", days, api_key)
    latest = max(mentions or mood, default=None)
    counts = [v for v in mentions.values() if v is not None]
    moods = [v for v in mood.values() if v is not None]
    return {
        "ticker": ticker,
        "latest": latest,
        "latest_mentions": mentions.get(latest),
        "total": sum(counts) if counts else None,
        "total_days": (len(counts), len(mentions)),
        "latest_mood": mood.get(latest),
        "average_mood": round(sum(moods) / len(moods)) if moods else None,
        "mood_days": (len(moods), len(mood)),
    }


def market_line(days, api_key):
    data = api_get("get_market_index", {"days": days}, api_key)
    if not data or not data.get("series"):
        return "Whole market mood: no data"
    point = max(data["series"], key=lambda p: p["day"])
    if point["value"] is None:
        return f"Whole market mood: no value on {point['day']}"
    return f"Whole market mood: {point['value']} ({point['label']}) on {point['day']}"


def number(value, days=(0, 0)):
    """Format a value; '-' for a missing one, with the day count if days are missing."""
    if value is None:
        return "-"
    have, expected = days
    note = f" ({have} of {expected} days)" if have < expected else ""
    return f"{value:,}{note}"


def day_label(day):
    return f"{date.fromisoformat(day):%a} {day}" if day else "-"


def render(market, rows, days):
    rows = sorted(rows, key=lambda r: -1 if r["total"] is None else r["total"], reverse=True)
    lines = [f"Crowd mentions and mood, up to {days} days of data (UTC)", ""]
    if market:
        lines += [market, ""]
    lines += [
        "| Ticker | Latest day | Mentions that day | Mentions, all days | Mood that day | Mood average |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for r in rows:
        lines.append("| " + " | ".join([
            r["ticker"],
            day_label(r["latest"]),
            number(r["latest_mentions"]),
            number(r["total"], r["total_days"]),
            number(r["latest_mood"]),
            number(r["average_mood"], r["mood_days"]),
        ]) + " |")
    empty = [r["ticker"] for r in rows if r["latest"] is None]
    if empty:
        lines += ["", f"No data for {', '.join(empty)}: the ticker is unknown "
                  "to AssetFeed or has no mentions to show."]
    lines += [
        "",
        "Mood is the AssetFeed Sentiment Index: 0 very bearish, 100 very bullish. "
        "'-' means no value, not zero.",
        "Stocks are usually mentioned much less on weekends. This is not a trading signal.",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--tickers", help="Comma-separated US stock tickers "
                        f"(default: {','.join(DEFAULT_TICKERS)})")
    parser.add_argument("--days", type=int, choices=DAY_CHOICES, default=DEFAULT_DAYS,
                        help="Days of history (default: %(default)s; more needs a key "
                        "that allows it)")
    args = parser.parse_args(argv)
    tickers = DEFAULT_TICKERS
    if args.tickers:
        tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]

    api_key = get_api_key()
    if not api_key:
        print(f"{KEY_NAME} is not set; add it to the environment or to .env.", file=sys.stderr)
        return 2

    market, rows, error = None, [], None
    try:
        market = market_line(args.days, api_key)
        for ticker in tickers:
            rows.append(stock_row(ticker, args.days, api_key))
    except ApiStop as e:
        error = f"{e}\nNot checked: {', '.join(tickers[len(rows):])}"

    if rows:
        print(render(market, rows, args.days))
    if error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
