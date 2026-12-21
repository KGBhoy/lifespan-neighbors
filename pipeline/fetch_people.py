"""Build site/people.json: well-known people with birth and death dates, from Wikidata.

Queries Wikidata through the QLever endpoint (the public Wikidata endpoint times
out on these queries). Standard library only.

    python pipeline/fetch_people.py                  # defaults
    python pipeline/fetch_people.py --min-sitelinks 40

Each output record: q (Wikidata id), n (name), d (short description),
b / x (birth / death date, YYYY-MM-DD), v (suicide | homicide | execution | ""),
s (number of Wikipedia language editions, a rough fame proxy).
"""
import argparse
import json
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ENDPOINT = "https://qlever.dev/api/wikidata"
USER_AGENT = "lifespan-neighbors-pipeline/0.1"
SENSITIVE = {"Q10737": "suicide", "Q149086": "homicide", "Q8454": "execution"}
PREFIXES = """PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX schema: <http://schema.org/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
"""


def people_query(min_sitelinks: int, min_birth_year: int) -> str:
    return PREFIXES + f"""
SELECT ?item ?label ?desc ?birth ?death ?sl WHERE {{
  ?item wdt:P31 wd:Q5 ; wdt:P569 ?birth ; wdt:P570 ?death ; wikibase:sitelinks ?sl .
  FILTER(?sl >= {min_sitelinks})
  FILTER(YEAR(?birth) >= {min_birth_year})
  ?item rdfs:label ?label . FILTER(LANG(?label) = "en")
  OPTIONAL {{ ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }}
}}"""


def manner_query(min_sitelinks: int) -> str:
    values = " ".join(f"wd:{q}" for q in SENSITIVE)
    return PREFIXES + f"""
SELECT ?item ?m WHERE {{
  VALUES ?m {{ {values} }}
  ?item wdt:P1196 ?m ; wdt:P31 wd:Q5 ; wikibase:sitelinks ?sl .
  FILTER(?sl >= {min_sitelinks})
}}"""


def run(query: str, attempts: int = 3) -> list[dict]:
    url = ENDPOINT + "?" + urllib.parse.urlencode({"query": query})
    request = urllib.request.Request(url, headers={
        "Accept": "application/sparql-results+json", "User-Agent": USER_AGENT})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return json.load(response)["results"]["bindings"]
        except (OSError, ValueError):
            if attempt == attempts - 1:
                raise
            time.sleep(5 * (attempt + 1))
    return []


def qid(binding: dict) -> str:
    return binding["value"].rsplit("/", 1)[1]


def build(min_sitelinks: int, min_birth_year: int) -> list[dict]:
    manners = {qid(b["item"]): SENSITIVE[qid(b["m"])] for b in run(manner_query(min_sitelinks))}
    people: dict[str, dict] = {}
    for b in run(people_query(min_sitelinks, min_birth_year)):
        q = qid(b["item"])
        if q in people:  # several birth/death statements: keep the first
            continue
        try:
            born = date.fromisoformat(b["birth"]["value"][:10])
            died = date.fromisoformat(b["death"]["value"][:10])
        except (KeyError, ValueError):
            continue
        days = (died - born).days
        if days <= 0 or days > 120 * 366:
            continue
        desc = b.get("desc", {}).get("value", "").replace("–", "-")
        if len(desc) > 90:
            desc = desc[:87].rstrip() + "…"
        people[q] = {"q": q, "n": b["label"]["value"], "d": desc,
                     "b": born.isoformat(), "x": died.isoformat(),
                     "v": manners.get(q, ""), "s": int(b["sl"]["value"]), "_days": days}
    return sorted(people.values(), key=lambda r: r["_days"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-sitelinks", type=int, default=55)
    parser.add_argument("--min-birth-year", type=int, default=1800)
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).resolve().parent.parent / "site" / "people.json")
    args = parser.parse_args()
    rows = build(args.min_sitelinks, args.min_birth_year)
    # One record per line keeps diffs readable when the data is refreshed.
    lines = [json.dumps({k: v for k, v in r.items() if not k.startswith("_")}, ensure_ascii=False)
             for r in rows]
    args.out.write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8", newline="\n")
    flagged = sum(1 for r in rows if r["v"])
    print(f"Wrote {len(rows)} people ({flagged} with a sensitive manner of death) to {args.out}")


if __name__ == "__main__":
    main()
