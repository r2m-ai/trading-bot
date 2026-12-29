---
name: crowd-attention
description: Shows how often US stocks were mentioned over the last days of data (7 by default) and the crowd mood for them, using the AssetFeed API. Use it next to market-news-analyst when the user asks what people are talking about, or wants crowd context for a list of tickers. It needs ASSETFEED_API_KEY. It is context only and does not change any score or weight.
---

# Crowd Attention

## Overview

One script prints a Markdown table with, for each ticker:

- the latest day that has data, and the mentions on that day
- the total mentions over the returned days
- the mood on the latest day and its average (AssetFeed Sentiment Index, 0 very bearish to 100 very bullish)

The first line gives the mood of the whole market.

## Prerequisites

- An API key in `ASSETFEED_API_KEY`, set in the environment or in the repository's `.env`. API reference: https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=trading-bot
- Python 3.10+, standard library only.

If the key is not set, skip this skill.

## Usage

Run from the repository root:

```bash
python .claude/skills/crowd-attention/scripts/get_crowd_attention.py
python .claude/skills/crowd-attention/scripts/get_crowd_attention.py --tickers NVDA,PLTR,WIX
```

`--days` sets how much history is read: 3, 7 (default), 14, 30, 90, 180 or 365. More than 7 days needs a key that allows it; otherwise the script prints the reason the API gives.

Without `--tickers` it uses ten large US stocks: AAPL, MSFT, NVDA, GOOGL, AMZN, META, AVGO, TSLA, AMD, CRM. To check the names from a report, pass them in `--tickers`.

## Reading the table

- Data is delayed: the latest day can be the day before yesterday. Always quote the date shown in the table.
- `-` means there is no value, for example too few posts to tell the mood. It is not zero.
- Stocks are usually mentioned much less on weekends, so do not compare a Saturday or Sunday with a weekday.
- A mention count says how much a stock is talked about, not whether the price will move. This is not a trading signal.

## Tests

```bash
python -m pytest .claude/skills/crowd-attention/scripts/tests -q
```

The tests use mocked responses and need no key.
