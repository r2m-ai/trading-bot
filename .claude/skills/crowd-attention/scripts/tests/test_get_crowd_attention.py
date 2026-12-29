"""Tests for the crowd-attention skill. All API responses are mocked."""

import io
import json
import os
import sys
import urllib.error
import urllib.parse
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import get_crowd_attention as skill  # noqa: E402

# Seven days ending the day before yesterday, like a delayed response.
LAST = date.today() - timedelta(days=2)
DATES = [(LAST - timedelta(days=6 - i)).isoformat() for i in range(7)]


def chart(values):
    return {"success": True, "data": {"series": [
        {"date": d, "value": v} for d, v in zip(DATES, values)]}}


def market(values):
    return {"success": True, "data": {"series": [
        {"day": d, "value": v, "label": None if v is None else "Neutral"}
        for d, v in zip(DATES, values)]}}


class FakeApi:
    """Stands in for urlopen: answers by (endpoint, ticker, kind)."""

    def __init__(self, responses):
        self.responses = responses
        self.requests = []

    def __call__(self, request, timeout=None):
        url = urllib.parse.urlsplit(request.full_url)
        query = dict(urllib.parse.parse_qsl(url.query))
        endpoint = url.path.rsplit("/", 1)[-1]
        self.requests.append((endpoint, query, request.headers))
        answer = self.responses[(endpoint, query.get("identifier"), query.get("kind"))]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(request.full_url, answer, "error", {}, io.BytesIO(b"{}"))
        return io.BytesIO(json.dumps(answer).encode("utf-8"))


def responses(**tickers):
    out = {("get_market_index", None, None): market([50, 51, 52, 53, 54, 55, 56])}
    for ticker, (mentions, mood) in tickers.items():
        out[("get_chart_data", ticker, "mentions")] = mentions
        out[("get_chart_data", ticker, "index")] = mood
    return out


@pytest.fixture
def run(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("ASSETFEED_API_KEY", "test-key")
    monkeypatch.setattr(skill, "ENV_FILE", tmp_path / ".env")

    def _run(answers, *argv):
        api = FakeApi(answers)
        monkeypatch.setattr(skill.urllib.request, "urlopen", api)
        code = skill.main(list(argv))
        out = capsys.readouterr()
        return code, out.out, out.err, api

    return _run


def row(output, ticker):
    line = next(l for l in output.splitlines() if l.startswith(f"| {ticker} "))
    return [cell.strip() for cell in line.strip("|").split("|")]


def test_table_from_seven_days(run):
    answers = responses(AAPL=(chart([100, 200, 300, 400, 500, 600, 700]),
                              chart([40, 41, 42, 43, 44, 45, 46])))
    code, out, _, _ = run(answers, "--tickers", "aapl")

    assert code == 0
    cells = row(out, "AAPL")
    assert cells[1].endswith(DATES[-1])
    assert cells[2:] == ["700", "2,800", "46", "43"]
    assert f"Whole market mood: 56 (Neutral) on {DATES[-1]}" in out


def test_requests_seven_days_with_key_in_header(run):
    answers = responses(AAPL=(chart([1] * 7), chart([50] * 7)))
    _, _, _, api = run(answers, "--tickers", "AAPL")

    assert len(api.requests) == 3
    for _, query, headers in api.requests:
        assert query["days"] == "7"
        assert headers["Authorization"] == "Bearer test-key"
        assert "test-key" not in query.values()


def test_null_days_are_not_zero(run):
    answers = responses(AAPL=(chart([100, 200, 300, None, 500, 600, None]),
                              chart([40, 40, 40, None, 46, 46, None])))
    answers[("get_market_index", None, None)] = market([50, 51, 52, 53, 54, 55, None])
    _, out, _, _ = run(answers, "--tickers", "AAPL")

    cells = row(out, "AAPL")
    assert cells[2] == "-"
    assert cells[3] == "1,700 (5 of 7 days)"
    assert cells[4] == "-"
    assert cells[5] == "42 (5 of 7 days)"
    assert f"Whole market mood: no value on {DATES[-1]}" in out


def test_all_null_is_blank_not_zero(run):
    answers = responses(AAPL=(chart([None] * 7), chart([None] * 7)))
    _, out, _, _ = run(answers, "--tickers", "AAPL")

    assert row(out, "AAPL")[2:] == ["-", "-", "-", "-"]


def test_sorted_by_mentions_and_unknown_ticker_kept_last(run):
    answers = responses(
        AAPL=(chart([1] * 7), chart([50] * 7)),
        NVDA=(chart([9] * 7), chart([50] * 7)),
        ZZZZ=(404, 422),
    )
    code, out, _, _ = run(answers, "--tickers", "ZZZZ,AAPL,NVDA")

    assert code == 0
    order = [l.split("|")[1].strip() for l in out.splitlines() if l.startswith("| ")][1:]
    assert order == ["NVDA", "AAPL", "ZZZZ"]
    assert row(out, "ZZZZ")[1:] == ["-", "-", "-", "-", "-"]


@pytest.mark.parametrize("status", [401, 403, 429])
def test_refusal_stops_and_keeps_earlier_rows(run, status):
    answers = responses(
        AAPL=(chart([1] * 7), chart([50] * 7)),
        NVDA=(status, status),
        MSFT=(chart([1] * 7), chart([50] * 7)),
    )
    code, out, err, api = run(answers, "--tickers", "AAPL,NVDA,MSFT")

    assert code == 1
    assert f"HTTP {status}" in err
    assert "test-key" not in out + err
    assert "| AAPL " in out
    assert "MSFT" not in out
    assert not any(q.get("identifier") == "MSFT" for _, q, _ in api.requests)


def test_server_error_is_reported_not_shown_as_no_data(run):
    answers = responses(AAPL=(500, chart([50] * 7)))
    code, _, err, _ = run(answers, "--tickers", "AAPL")

    assert code == 1
    assert "HTTP 500" in err


def test_default_list_has_ten_stocks(run):
    answers = responses(**{t: (chart([1] * 7), chart([50] * 7)) for t in skill.DEFAULT_TICKERS})
    code, _, _, api = run(answers)

    assert code == 0
    assert len(skill.DEFAULT_TICKERS) == 10
    assert len(api.requests) == 21


def test_without_key_nothing_is_requested(run, monkeypatch):
    monkeypatch.delenv("ASSETFEED_API_KEY")
    code, out, err, api = run({})

    assert code == 2
    assert "ASSETFEED_API_KEY" in err
    assert api.requests == []
    assert out == ""


def test_key_can_come_from_env_file(run, monkeypatch, tmp_path):
    monkeypatch.delenv("ASSETFEED_API_KEY")
    (tmp_path / ".env").write_text("OTHER=1\nASSETFEED_API_KEY='file-key'\n", encoding="utf-8")
    answers = responses(AAPL=(chart([1] * 7), chart([50] * 7)))
    code, _, _, api = run(answers, "--tickers", "AAPL")

    assert code == 0
    assert api.requests[0][2]["Authorization"] == "Bearer file-key"


def test_env_file_is_in_the_repository_root():
    root = skill.Path(__file__).resolve().parents[5]
    assert skill.ENV_FILE == root / ".env"


def test_days_can_be_raised(run):
    answers = responses(AAPL=(chart([1] * 7), chart([50] * 7)))
    code, out, _, api = run(answers, "--tickers", "AAPL", "--days", "30")

    assert code == 0
    assert [q["days"] for _, q, _ in api.requests] == ["30", "30", "30"]
    assert "up to 30 days" in out


def test_unsupported_days_value_requests_nothing(run):
    with pytest.raises(SystemExit) as stop:
        run({}, "--days", "10")

    assert stop.value.code == 2


@pytest.mark.parametrize("status, words", [
    (401, "rejected the API key"),
    (402, "limit is used up"),
    (403, "refused the request"),
    (429, "limit is used up"),
])
def test_refusal_says_what_happened(run, status, words):
    answers = responses(AAPL=(chart([1] * 7), chart([50] * 7)),
                        NVDA=(status, status))
    _, _, err, _ = run(answers, "--tickers", "AAPL,NVDA,MSFT")

    assert words in err
    assert "Not checked: NVDA, MSFT" in err


def test_reason_sent_by_the_api_is_shown(run, monkeypatch, capsys):
    def refuse(request, timeout=None):
        body = {"success": False, "error": {"code": "tier_restricted",
                                            "message": "Request 7 days or fewer."}}
        raise urllib.error.HTTPError(request.full_url, 403, "error", {},
                                     io.BytesIO(json.dumps(body).encode("utf-8")))

    monkeypatch.setattr(skill.urllib.request, "urlopen", refuse)
    code = skill.main(["--days", "90"])
    out = capsys.readouterr()

    assert code == 1
    assert out.out == ""
    assert "Request 7 days or fewer." in out.err


def test_ticker_without_data_is_explained(run):
    answers = responses(AAPL=(chart([1] * 7), chart([50] * 7)),
                        ZZZZ=(422, 422))
    _, out, _, _ = run(answers, "--tickers", "AAPL,ZZZZ")

    assert "No data for ZZZZ" in out
    assert "No data for AAPL" not in out
