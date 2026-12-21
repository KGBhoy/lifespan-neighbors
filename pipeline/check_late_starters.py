"""Check site/late_starters.csv against Wikipedia and Wikidata, and fill in sources.

For each row:
- find the person's English Wikipedia article (following redirects) and Wikidata id
- compare birth_year with Wikidata's date of birth
- check that event_year appears in the article text
- set source_url to the article, and wikidata to the id

The result column `check` says "ok" or lists what a person should look at.
Rows are never deleted or silently corrected.

    python pipeline/check_late_starters.py
"""
import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CSV_PATH = Path(__file__).resolve().parent.parent / "site" / "late_starters.csv"
USER_AGENT = "lifespan-neighbors-pipeline/0.2 (open-source data script)"
COLUMNS = ["name", "birth_year", "event_year", "what", "field", "source_url", "wikidata", "check"]


def get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(6):
        wait = 5 * 2 ** attempt
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return {}
            if exc.code != 429 and exc.code < 500:
                raise
            wait = int(exc.headers.get("Retry-After") or 0) or wait
        except OSError:
            pass
        time.sleep(min(wait, 120))
    raise OSError(f"failed: {url}")


def article(name: str) -> tuple[str, str, str]:
    """(title, wikidata id, plain text) of the English article, or empty strings."""
    params = {"action": "query", "format": "json", "redirects": 1, "titles": name,
              "prop": "extracts|pageprops", "explaintext": 1, "ppprop": "wikibase_item"}
    data = get_json("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params))
    for page in data.get("query", {}).get("pages", {}).values():
        if "missing" in page:
            continue
        return page["title"], page.get("pageprops", {}).get("wikibase_item", ""), page.get("extract", "")
    return "", "", ""


def birth_years(qid: str) -> set[int]:
    data = get_json("https://www.wikidata.org/wiki/Special:EntityData/" + qid + ".json")
    claims = data.get("entities", {}).get(qid, {}).get("claims", {}).get("P569", [])
    years = set()
    for claim in claims:
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("time", "")
        match = re.match(r"[+-](\d{4})", value)
        if match:
            years.add(int(match.group(1)))
    return years


def main() -> None:
    with CSV_PATH.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    problems = 0
    for row in rows:
        notes = []
        title, qid, text = article(row["name"])
        if not title:
            notes.append("no English Wikipedia article found")
        else:
            row["source_url"] = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
            row["wikidata"] = qid
            years = birth_years(qid) if qid else set()
            if not years:
                notes.append("no birth date on Wikidata")
            elif int(row["birth_year"]) not in years:
                notes.append(f"birth year {row['birth_year']} but Wikidata says {'/'.join(map(str, sorted(years)))}")
            if row["event_year"] not in text:
                notes.append(f"event year {row['event_year']} not in the article")
        row["check"] = "; ".join(notes) or "ok"
        problems += bool(notes)
        print(f"{row['name']}: {row['check']}")
        time.sleep(1)  # gentle on Wikipedia's API
    with CSV_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows({c: row.get(c, "") for c in COLUMNS} for row in rows)
    print(f"\n{len(rows) - problems} ok, {problems} to review. Updated {CSV_PATH}")


if __name__ == "__main__":
    main()
