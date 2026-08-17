"""Tests for webz_news, all offline.

sample_response.json is a real Webz.io reply with the token replaced, so the
parsing tests run against the shape the API actually returns rather than a
hand-written guess at it.
"""

from __future__ import annotations

import csv
import io
import json
import pathlib

import pytest

import webz_news

FIXTURE = json.loads(
    (pathlib.Path(__file__).parent / "sample_response.json").read_text(encoding="utf-8")
)


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload
        self.status_code = 200

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict:
        return self._payload


def test_query_passes_text_through_untouched():
    assert webz_news.build_query('"supply chain"', {}) == '"supply chain"'


def test_query_appends_a_single_filter_without_parentheses():
    query = webz_news.build_query("bitcoin", {"language": ["english"]})
    assert query == 'bitcoin AND language:"english"'


def test_query_ors_repeated_values_inside_parentheses():
    query = webz_news.build_query("bitcoin", {"country": ["US", "GB"]})
    assert query == 'bitcoin AND (country:"US" OR country:"GB")'


def test_query_works_with_filters_and_no_search_text():
    query = webz_news.build_query("", {"country": ["IL"]})
    assert query == 'country:"IL"'


def test_empty_filter_lists_are_skipped():
    query = webz_news.build_query("bitcoin", {"country": [], "language": None})
    assert query == "bitcoin"


def test_flatten_reads_nested_thread_and_entity_fields():
    row = webz_news.flatten(FIXTURE["posts"][0])
    post = FIXTURE["posts"][0]

    assert row["uuid"] == post["uuid"]
    assert row["site"] == post["thread"]["site"]
    assert row["country"] == post["thread"]["country"]
    assert row["domain_rank"] == post["thread"]["domain_rank"]
    assert row["sentiment"] == post["sentiment"]


def test_flatten_joins_lists_with_semicolons():
    row = webz_news.flatten(FIXTURE["posts"][0])
    assert "," not in row["categories"] or "; " in row["categories"]
    assert isinstance(row["topics"], str)


def test_flatten_survives_an_empty_post():
    """COLUMNS is derived this way, so a missing key must never raise."""
    row = webz_news.flatten({})
    assert set(row) == set(webz_news.COLUMNS)
    assert row["categories"] == ""
    assert row["text"] == ""


def test_redact_hides_the_token():
    url = "https://api.webz.io/api/news?token=abc123&q=x"
    assert webz_news.redact(url, "abc123") == "https://api.webz.io/api/news?token=<token>&q=x"


def test_redact_is_safe_when_there_is_no_token():
    assert webz_news.redact("no token here", "") == "no token here"


def test_write_csv_round_trips(tmp_path):
    out = tmp_path / "news.csv"
    webz_news.write_csv(FIXTURE["posts"], str(out))

    rows = list(csv.DictReader(io.open(out, encoding="utf-8")))
    assert len(rows) == 2
    assert list(rows[0]) == webz_news.COLUMNS
    assert rows[0]["uuid"] == FIXTURE["posts"][0]["uuid"]


def test_write_csv_writes_a_header_even_with_no_results(tmp_path):
    out = tmp_path / "empty.csv"
    webz_news.write_csv([], str(out))

    assert io.open(out, encoding="utf-8").read().strip() == ",".join(webz_news.COLUMNS)


def test_search_stops_at_max_results_instead_of_following_next_forever(monkeypatch):
    """The fixture always carries a `next` link, so only max_results ends the loop."""
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return FakeResponse(FIXTURE)

    monkeypatch.setattr(webz_news.requests, "get", fake_get)
    posts, stats = webz_news.search("tok", "bitcoin", size=10, max_results=5)

    assert len(posts) == 5
    assert stats["calls"] == 3
    assert stats["page_size"] == 2


def test_search_sends_the_token_once_then_follows_next(monkeypatch):
    """`next` already contains every parameter, so resending params would duplicate them."""
    seen = []

    def fake_get(url, **kwargs):
        seen.append((url, kwargs.get("params")))
        return FakeResponse(FIXTURE)

    monkeypatch.setattr(webz_news.requests, "get", fake_get)
    webz_news.search("tok", "bitcoin", size=10, max_results=4)

    assert seen[0][1]["token"] == "tok"
    assert seen[1][1] is None
    assert seen[1][0].startswith(webz_news.API_ROOT + "/api/news?")


def test_search_totals_the_cost_of_every_request(monkeypatch):
    monkeypatch.setattr(
        webz_news.requests, "get", lambda url, **kw: FakeResponse(FIXTURE)
    )
    _, stats = webz_news.search("tok", "bitcoin", size=10, max_results=4)

    assert stats["spent"] == pytest.approx(float(FIXTURE["cost"]) * 2)


def test_days_flag_becomes_a_millisecond_timestamp(monkeypatch):
    captured = {}

    def fake_search(token, query, size, max_results, since_ms=None):
        captured["since_ms"] = since_ms
        return [], {"calls": 1, "spent": 0.0, "balance": "1", "total_results": "0", "page_size": 0}

    monkeypatch.setattr(webz_news, "search", fake_search)
    monkeypatch.setattr(webz_news, "write_csv", lambda posts, path: None)

    webz_news.main(["bitcoin", "--days", "1", "--token", "tok"])

    # Milliseconds since the epoch is a 13 digit number well into the future.
    assert captured["since_ms"] > 1_000_000_000_000


def test_missing_token_exits_with_a_usage_error(monkeypatch):
    monkeypatch.delenv("WEBZ_TOKEN", raising=False)
    assert webz_news.main(["bitcoin"]) == 2


def test_dry_run_needs_no_token_and_spends_nothing(monkeypatch):
    monkeypatch.delenv("WEBZ_TOKEN", raising=False)

    def explode(*args, **kwargs):
        raise AssertionError("dry run must not call the API")

    monkeypatch.setattr(webz_news.requests, "get", explode)
    assert webz_news.main(["bitcoin", "--dry-run"]) == 0


def test_repeated_filter_flags_collect_into_a_list():
    args = webz_news.parse_args(
        ["bitcoin", "--country", "US", "--country", "GB", "--site-type", "news"]
    )
    assert args.country == ["US", "GB"]
    assert args.site_type == ["news"]
