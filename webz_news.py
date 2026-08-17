#!/usr/bin/env python3
"""Search the Webz.io News API from a terminal and save the articles to CSV.

    export WEBZ_TOKEN=your-token
    python webz_news.py "climate policy" --country US --days 7 -o climate.csv

The trial plan returns at most 10 articles per request and rewrites a larger
`size` down to 10, so asking for 50 articles costs five requests. Every request
prints its running cost and the balance left, and the defaults stop at one
request so a first run is cheap.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from typing import Any

import requests

API_ROOT = "https://api.webz.io"
NEWS_PATH = "/api/news"
TIMEOUT_SECONDS = 30

# Each flag maps to a field the API understands inside the `q` parameter.
# Repeat a flag to OR its values, which is how the Webz.io dashboard builds its
# own query strings: (country:"US" OR country:"GB") AND language:"english"
FILTERS = {
    "language": "language",
    "country": "country",
    "sentiment": "sentiment",
    "category": "category",
    "site": "site",
    "site_type": "site_type",
    "source_type": "trust.source.type",
}


def build_query(text: str, filters: dict[str, list[str]]) -> str:
    """Combine free text and filter values into one Webz.io `q` expression.

    Values for the same field are OR'd inside parentheses, then every group is
    AND'd together. Text is passed through untouched so you can use the API's
    own syntax, including "quoted phrases" and boolean operators.
    """
    parts = []
    if text:
        parts.append(text)

    for field, values in filters.items():
        if not values:
            continue
        clause = " OR ".join(f'{field}:"{value}"' for value in values)
        parts.append(f"({clause})" if len(values) > 1 else clause)

    return " AND ".join(parts)


def _join(values: list[Any] | None) -> str:
    """Flatten a list into one cell, split by semicolons.

    News categories and topics are full of commas, so a comma separator here
    would be unreadable once the file is open in a spreadsheet.
    """
    return "; ".join(str(value) for value in values or [])


def _names(entities: list[dict] | None) -> list[str]:
    return [entity.get("name", "") for entity in entities or []]


def flatten(post: dict[str, Any]) -> dict[str, Any]:
    """Reduce one nested API post to a flat row.

    Called with an empty dict to derive the CSV header, so every lookup has to
    tolerate missing keys.
    """
    thread = post.get("thread") or {}
    entities = post.get("entities") or {}
    facebook = (thread.get("social") or {}).get("facebook") or {}

    return {
        "uuid": post.get("uuid"),
        "published": post.get("published"),
        "crawled": post.get("crawled"),
        "title": post.get("title"),
        "url": post.get("url"),
        "author": post.get("author"),
        "site": thread.get("site"),
        "site_title": thread.get("site_title"),
        "site_type": thread.get("site_type"),
        "country": thread.get("country"),
        "domain_rank": thread.get("domain_rank"),
        "language": post.get("language"),
        "sentiment": post.get("sentiment"),
        "categories": _join(post.get("categories")),
        "topics": _join(post.get("topics")),
        "persons": _join(_names(entities.get("persons"))),
        "locations": _join(_names(entities.get("locations"))),
        "organizations": _join(_names(entities.get("organizations"))),
        "breaking": post.get("breaking"),
        "webz_reporter": post.get("webz_reporter"),
        "facebook_shares": facebook.get("shares"),
        "replies_count": thread.get("replies_count"),
        "text": (post.get("text") or "").strip(),
    }


COLUMNS = list(flatten({}).keys())


def redact(text: str, token: str) -> str:
    """Hide the token before anything reaches a terminal or a log file.

    The `next` link the API returns for pagination has the token baked into it,
    so printing a response URL raw would leak the key.
    """
    return text.replace(token, "<token>") if token else text


def search(
    token: str,
    query: str,
    size: int,
    max_results: int,
    since_ms: int | None = None,
) -> tuple[list[dict], dict]:
    """Fetch articles, following the API's `next` link until max_results is hit.

    Returns the raw posts and a summary of what the run cost.
    """
    url = API_ROOT + NEWS_PATH
    params: dict[str, Any] | None = {
        "token": token,
        "q": query,
        "size": size,
        "sort": "crawled",
        "format": "json",
    }
    if since_ms:
        params["ts"] = since_ms

    posts: list[dict] = []
    stats = {
        "calls": 0,
        "spent": 0.0,
        "balance": None,
        "total_results": None,
        "page_size": None,
    }

    while url and len(posts) < max_results:
        response = requests.get(
            url,
            params=params,
            headers={"Accept": "application/json"},
            timeout=TIMEOUT_SECONDS,
        )
        # Every parameter, the token included, is already inside `next`.
        params = None
        response.raise_for_status()
        payload = response.json()

        page = payload.get("posts") or []
        posts.extend(page)
        stats["calls"] += 1
        stats["spent"] += float(payload.get("cost") or 0)
        stats["balance"] = payload.get("balance")
        stats["total_results"] = payload.get("total_results")
        if stats["page_size"] is None:
            stats["page_size"] = len(page)

        # Spending happens one request at a time, so show it as it goes rather
        # than only in a summary. A long run stays interruptible.
        print(
            f"request {stats['calls']}: {len(posts)} articles, "
            f"balance {payload.get('balance')}",
            file=sys.stderr,
        )

        if payload.get("warnings"):
            print(f"api warning: {payload['warnings']}", file=sys.stderr)

        following = payload.get("next")
        url = API_ROOT + following if following else None

    return posts[:max_results], stats


def write_csv(posts: list[dict], path: str) -> None:
    """Write rows as UTF-8. Excel needs an explicit UTF-8 import for this file."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for post in posts:
            writer.writerow(flatten(post))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search Webz.io news and write the results to CSV.",
        epilog='example: python webz_news.py \'"supply chain"\' --country US --days 3',
    )
    parser.add_argument("query", help="search text, or an empty string to filter only")
    parser.add_argument("-o", "--out", default="news.csv", help="output path")
    parser.add_argument(
        "--size",
        type=int,
        default=10,
        help="articles per request, capped by your plan (default 10)",
    )
    parser.add_argument(
        "--max",
        type=int,
        default=10,
        dest="max_results",
        help="stop after this many articles (default 10, one request)",
    )
    parser.add_argument(
        "--days", type=int, help="only articles crawled in the last N days"
    )
    parser.add_argument(
        "--token", help="API token, otherwise read from WEBZ_TOKEN"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the query and exit without spending a request",
    )

    for flag in FILTERS:
        parser.add_argument(
            f"--{flag.replace('_', '-')}",
            action="append",
            metavar="VALUE",
            help=f"filter on {FILTERS[flag]}, repeat to match any of several",
        )

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    token = args.token or os.environ.get("WEBZ_TOKEN", "")
    if not token and not args.dry_run:
        print(
            "No token. Set WEBZ_TOKEN or pass --token.\n"
            "Get one at https://webz.io",
            file=sys.stderr,
        )
        return 2

    filters = {FILTERS[flag]: getattr(args, flag) for flag in FILTERS}
    query = build_query(args.query, filters)

    since_ms = None
    if args.days:
        since_ms = int((time.time() - args.days * 86400) * 1000)

    if args.dry_run:
        print(f"q       {query}")
        print(f"size    {args.size}")
        print(f"max     {args.max_results}")
        print(f"ts      {since_ms or 'not set'}")
        print(f"out     {args.out}")
        return 0

    try:
        posts, stats = search(token, query, args.size, args.max_results, since_ms)
    except requests.HTTPError as error:
        status = error.response.status_code
        hint = {
            401: "the token was rejected",
            403: "the token was rejected",
            429: "too many requests, wait and retry",
        }.get(status, "")
        print(f"HTTP {status} {hint}".rstrip(), file=sys.stderr)
        print(redact(error.response.text[:400], token), file=sys.stderr)
        return 1
    except requests.RequestException as error:
        print(redact(str(error), token), file=sys.stderr)
        return 1

    write_csv(posts, args.out)

    if stats["page_size"] and stats["page_size"] < args.size:
        print(
            f"note: asked for {args.size} per request, the API returned "
            f"{stats['page_size']}. Your plan caps the page size.",
            file=sys.stderr,
        )

    print(f"{len(posts)} articles -> {args.out}")
    print(f"{stats['total_results']} matched the query in total")
    print(
        f"{stats['calls']} request(s), cost {stats['spent']:.3f}, "
        f"balance left {stats['balance']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
