"""Suggest late starters from Wikidata, for a person to review.

A candidate is a well-known person whose earliest dated notable work (Wikidata
P800, dated by publication date P577 or inception P571) came at --min-age or
older: a rough sign that they became known late. Output goes to
data/late_starter_candidates.csv, most widely known first, skipping people
already in data/late_starters.csv. Nothing is added to the real list
automatically: Wikidata often lists only someone's most famous works, so a late
"earliest notable work" can hide an earlier career.

    python pipeline/suggest_late_starters.py
    python pipeline/suggest_late_starters.py --min-age 55 --min-sitelinks 30
"""
import argparse
import csv
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QLEVER = "https://qlever.dev/api/wikidata"
USER_AGENT = "lifespan-neighbors-pipeline/0.2 (open-source data script)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-age", type=int, default=45)
    parser.add_argument("--min-sitelinks", type=int, default=40)
    parser.add_argument("--limit", type=int, default=300)
    args = parser.parse_args()

    query = f"""PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX schema: <http://schema.org/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?item ?label ?mul ?desc ?sl (MIN(YEAR(?birth)) AS ?by) (MIN(YEAR(?wd)) AS ?wy)
       (SAMPLE(?wlabel) AS ?work) WHERE {{
  ?item wdt:P31 wd:Q5 ; wdt:P569 ?birth ; wikibase:sitelinks ?sl ; wdt:P800 ?w .
  FILTER(?sl >= {args.min_sitelinks})
  # Politicians, monarchs and clergy: their dated "works" are mostly speeches,
  # memoirs and decrees written in office, which says nothing about starting late.
  FILTER NOT EXISTS {{ ?item wdt:P106/wdt:P279* ?skip . VALUES ?skip {{ wd:Q82955 wd:Q116 wd:Q250867 }} }}
  {{ ?w wdt:P577 ?wd }} UNION {{ ?w wdt:P571 ?wd }}
  # Many names are now stored only as an all-languages ("mul") label.
  OPTIONAL {{ ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }}
  OPTIONAL {{ ?item rdfs:label ?mul . FILTER(LANG(?mul) = "mul") }}
  OPTIONAL {{ ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }}
  OPTIONAL {{ ?w rdfs:label ?wlabel . FILTER(LANG(?wlabel) = "en") }}
}}
GROUP BY ?item ?label ?mul ?desc ?sl"""
    url = QLEVER + "?" + urllib.parse.urlencode({"query": query})
    request = urllib.request.Request(url, headers={
        "Accept": "application/sparql-results+json", "User-Agent": USER_AGENT})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                rows = json.load(response)["results"]["bindings"]
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and exc.code < 500 or attempt == 4:
                raise
            time.sleep(int(exc.headers.get("Retry-After") or 0) or 30 * (attempt + 1))

    with (ROOT / "data" / "late_starters.csv").open(encoding="utf-8", newline="") as f:
        known = {r.get("wikidata") for r in csv.DictReader(f)} - {"", None}

    out = []
    for b in rows:
        q = b["item"]["value"].rsplit("/", 1)[1]
        if "by" not in b or "wy" not in b:  # a date Wikidata couldn't give a year for
            continue
        by, wy = int(b["by"]["value"]), int(b["wy"]["value"])
        age = wy - by
        name = (b.get("label") or b.get("mul") or {}).get("value")
        if not name or q in known or not (args.min_age <= age <= 105):
            continue
        out.append({"name": name, "description": b.get("desc", {}).get("value", ""),
                    "birth_year": by, "earliest_notable_work_year": wy, "approx_age": age,
                    "example_work": b.get("work", {}).get("value", ""), "sitelinks": int(b["sl"]["value"]),
                    "wikidata": q})
    out.sort(key=lambda r: r["sitelinks"], reverse=True)
    out = out[:args.limit]
    path = ROOT / "data" / "late_starter_candidates.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(out[0]) if out else ["name"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(out)
    print(f"Wrote {len(out)} candidates to {path}")
    for r in out[:15]:
        print(f"  {r['name']} ({r['birth_year']}): {r['example_work']!r}, earliest dated {r['earliest_notable_work_year']}, ~{r['approx_age']}")


if __name__ == "__main__":
    main()
