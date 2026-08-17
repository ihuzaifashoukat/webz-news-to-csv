# webz-news-to-csv

[![tests](https://github.com/ihuzaifashoukat/webz-news-to-csv/actions/workflows/test.yml/badge.svg)](https://github.com/ihuzaifashoukat/webz-news-to-csv/actions/workflows/test.yml)

Search the [Webz.io News Search API](https://docs.tools.webz.io/docs/webz/news-search) from a terminal and save the articles as a CSV.

One file, one dependency. You give it a topic and some filters, it gives you a flat table of articles with source, country, language, sentiment, categories and the people and companies the API extracted from each story.

```
python webz_news.py "supply chain" --country US --days 7 -o supply.csv
```

```
request 1: 10 articles, balance 4.195
10 articles -> supply.csv
3747 matched the query in total
1 request(s), cost 0.060, balance left 4.195
```

## Setup

```bash
git clone https://github.com/ihuzaifashoukat/webz-news-to-csv
cd webz-news-to-csv
pip install -r requirements.txt
export WEBZ_TOKEN=your-token
```

On Windows use `set WEBZ_TOKEN=your-token`. Tokens come from [webz.io](https://webz.io). The script reads `WEBZ_TOKEN` from the environment, and `--token` overrides it if you would rather pass it inline.

## Examples

Positive coverage of one company, last three days:

```bash
python webz_news.py "Trinity Biotech" --sentiment positive --days 3
```

Two countries at once. Repeat a flag and the values get OR'd together:

```bash
python webz_news.py bitcoin --country US --country GB --language english
```

No search text at all, just a source filter. Useful for pulling everything a single outlet published:

```bash
python webz_news.py "" --site quiverquant.com -o quiver.csv
```

Fifty articles instead of ten. This costs five requests, see the note on cost below:

```bash
python webz_news.py "interest rates" --max 50
```

Check what a query will look like before spending anything:

```bash
python webz_news.py "interest rates" --country US --days 7 --dry-run
```

## Filters

Each flag becomes a `field:"value"` clause inside the API's `q` parameter. Repeat a flag to match any of several values.

| Flag | Query field |
|---|---|
| `--language` | `language` |
| `--country` | `country` |
| `--sentiment` | `sentiment` |
| `--category` | `category` |
| `--site` | `site` |
| `--site-type` | `site_type` |
| `--source-type` | `trust.source.type` |

So `--country US --country GB --language english` builds:

```
(country:"US" OR country:"GB") AND language:"english"
```

The search text itself is passed through untouched, so the API's own syntax still works. Quote a phrase to keep it together, and boolean operators behave the way the API documents them:

```bash
python webz_news.py '"central bank" AND (inflation OR deflation)'
```

## Cost

Worth knowing before you run this in a loop, because it surprised me while building it.

Two things I measured against a trial token:

- A request asking for `size=100` came back with 10 articles, and the pagination link the API returned had been rewritten to `size=10`. The plan caps the page, quietly. The CLI prints a note when that happens.
- Requests are not billed at a flat rate. A 3 article request cost 0.025 and a 10 article request cost 0.060 against the same balance.

Together those mean `--max 50` is five requests, not one. So the defaults here stop at 10 articles in a single request, the balance prints after every request, and a long run stays interruptible with Ctrl-C rather than silently draining a trial. Raise `--max` when you actually want the pages.

## What lands in the CSV

23 columns, written as UTF-8. The nested parts of the API response get flattened: `thread.site` becomes `site`, and the entity lists become semicolon separated names.

`uuid`, `published`, `crawled`, `title`, `url`, `author`, `site`, `site_title`, `site_type`, `country`, `domain_rank`, `language`, `sentiment`, `categories`, `topics`, `persons`, `locations`, `organizations`, `breaking`, `webz_reporter`, `facebook_shares`, `replies_count`, `text`

Semicolons separate list values because news categories are full of commas and a comma separator turns unreadable the moment you open the file. Loading it is the usual one liner:

```python
import pandas as pd
df = pd.read_csv("supply.csv")
df.groupby("sentiment").size()
```

If you open the file in Excel, import it as UTF-8 rather than double clicking, or accented names in the `persons` column will look wrong.

## Tests

```bash
python -m pytest -q
```

19 tests, no network calls. `sample_response.json` is a real API reply with the token replaced, so the parsing tests run against the shape the API actually returns instead of a guess at it. Tested on Python 3.13.

## Notes and limits

The token never gets written to a file or printed. That matters more than it sounds: the `next` link the API returns for pagination has your token embedded in it, so anything that logs a response URL leaks the key. `redact()` exists for that reason and is covered by a test.

Things this deliberately does not do. There is no caching, so re-running the same query costs the same again. Sorting is fixed to `crawled`. It holds all results in memory before writing, which is fine at these page sizes and would need rethinking for a firehose. And I have only exercised it against a trial token, so a paid plan may well allow larger pages than the cap I hit.

MIT licensed. Built by [Huzaifa Shoukat](https://huzaifashoukat.me).
