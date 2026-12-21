"""Build site/people.json: well-known people with birth and death dates.

1. Wikidata (through the QLever endpoint, since the public endpoint times out on
   these queries): every person born since --min-birth-year who has died, has an
   English Wikipedia article and at least --min-sitelinks language editions.
2. Each person's field (writing, music, sport...) from their occupations.
3. Manner of death, to flag suicide, homicide and execution.
4. English Wikipedia page views for one month, the fame ranking, from
   Wikimedia's monthly dump file (streamed, never saved). The counts are cached
   in pipeline/.cache/, so the download happens once per month.
5. The --top people by page views are written out, sorted by lifespan.

    python pipeline/fetch_people.py
    python pipeline/fetch_people.py --top 4000 --month 2026-10

Record fields: q Wikidata id, n name, d short description, b/x birth/death date,
f field, v "suicide" | "homicide" | "execution" | "", k 1 if known mainly for
atrocities or violent crime, p page views (one month),
w English Wikipedia title. Standard library only.
"""
import argparse
import bz2
import json
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(__file__).resolve().parent / ".cache"
QLEVER = "https://qlever.dev/api/wikidata"
DUMP = ("https://dumps.wikimedia.org/other/pageview_complete/monthly/"
        "{year}/{month}/pageviews-{yyyymm}-user.bz2")
USER_AGENT = "lifespan-neighbors-pipeline/0.2 (open-source data script)"
SENSITIVE = {"Q10737": "suicide", "Q149086": "homicide", "Q8454": "execution"}
# Known mainly for atrocities or violent crime: hidden by default on the page.
CONVICTED_OF = ["Q132821", "Q135010", "Q173462", "Q41397", "Q7283"]  # murder, war crime, crime against humanity, genocide, terrorism
MEMBER_OF = ["Q7320", "Q153721"]                                     # Nazi Party, SS
NOTORIOUS_WORDS = ("nazi", "serial killer", "mass murderer", "war criminal", "terrorist", "SS officer")

# Broad fields, each defined by Wikidata occupation classes; an occupation counts
# for a field if it is that class or a subclass of it. Order breaks ties.
FIELDS = {
    "sport": ["Q2066131", "Q50995749"],                       # athlete, sportsperson
    "film & TV": ["Q33999", "Q2526255", "Q947873", "Q245068"],  # actor, director, presenter, comedian
    "music": ["Q639669", "Q36834", "Q177220"],                  # musician, composer, singer
    "writing": ["Q36180", "Q49757", "Q1930187"],                # writer, poet, journalist
    # Not "artist" (Q483501): in Wikidata actors, writers and musicians are artists too.
    "art": ["Q3391743", "Q42973", "Q33231", "Q5322166"],        # visual artist, architect, photographer, designer
    "science": ["Q901", "Q170790", "Q81096", "Q39631", "Q205375", "Q4964182"],
    "business": ["Q43845", "Q131524"],                          # businessperson, entrepreneur
    "exploration": ["Q11900058", "Q11631", "Q2095549"],         # explorer, astronaut, aviator
    "military": ["Q47064", "Q189290"],
    "religion": ["Q250867", "Q1234713", "Q15995642"],
    "politics": ["Q82955", "Q116", "Q193391", "Q15253558"],     # politician, monarch, diplomat, activist
}
TOP_TO_FIELD = {q: f for f, qs in FIELDS.items() for q in qs}
FIELD_ORDER = list(FIELDS)

PREFIXES = """PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX schema: <http://schema.org/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
"""


def pool_filter(min_sitelinks: int, min_birth_year: int) -> str:
    return f"""?item wdt:P31 wd:Q5 ; wdt:P569 ?birth ; wdt:P570 ?death ; wikibase:sitelinks ?sl .
  FILTER(?sl >= {min_sitelinks}) FILTER(YEAR(?birth) >= {min_birth_year})
  ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title ."""


def sparql(query: str, attempts: int = 3) -> list[dict]:
    url = QLEVER + "?" + urllib.parse.urlencode({"query": PREFIXES + query})
    request = urllib.request.Request(url, headers={
        "Accept": "application/sparql-results+json", "User-Agent": USER_AGENT})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                return json.load(response)["results"]["bindings"]
        except (OSError, ValueError):
            if attempt == attempts - 1:
                raise
            time.sleep(10 * (attempt + 1))
    return []


def qid(binding: dict) -> str:
    return binding["value"].rsplit("/", 1)[1]


def fetch_pool(min_sitelinks: int, min_birth_year: int) -> dict[str, dict]:
    rows = sparql(f"""SELECT ?item ?label ?desc ?birth ?death ?title WHERE {{
  {pool_filter(min_sitelinks, min_birth_year)}
  ?item rdfs:label ?label . FILTER(LANG(?label) = "en")
  OPTIONAL {{ ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }}
}}""")
    people: dict[str, dict] = {}
    for b in rows:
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
        people[q] = {"q": q, "n": b["label"]["value"], "d": desc, "b": born.isoformat(),
                     "x": died.isoformat(), "f": "", "v": "", "p": 0,
                     "w": b["title"]["value"], "_days": days}
    return people


def fetch_fields(min_sitelinks: int, min_birth_year: int) -> dict[str, str]:
    tops = " ".join(f"wd:{q}" for q in TOP_TO_FIELD)
    rows = sparql(f"""SELECT DISTINCT ?item ?o ?top WHERE {{
  {pool_filter(min_sitelinks, min_birth_year)}
  ?item wdt:P106 ?o . VALUES ?top {{ {tops} }} ?o wdt:P279* ?top .
}}""")
    # Count each person's distinct occupations per field; most occupations wins.
    seen: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for b in rows:
        seen[qid(b["item"])][TOP_TO_FIELD[qid(b["top"])]].add(qid(b["o"]))
    return {q: max(fields, key=lambda f: (len(fields[f]), -FIELD_ORDER.index(f)))
            for q, fields in seen.items()}


def fetch_manners(min_sitelinks: int) -> dict[str, str]:
    values = " ".join(f"wd:{q}" for q in SENSITIVE)
    rows = sparql(f"""SELECT ?item ?m WHERE {{
  VALUES ?m {{ {values} }}
  ?item wdt:P1196 ?m ; wdt:P31 wd:Q5 ; wikibase:sitelinks ?sl . FILTER(?sl >= {min_sitelinks})
}}""")
    return {qid(b["item"]): SENSITIVE[qid(b["m"])] for b in rows}


def fetch_notorious(min_sitelinks: int) -> set[str]:
    conv = " ".join(f"wd:{q}" for q in CONVICTED_OF)
    mem = " ".join(f"wd:{q}" for q in MEMBER_OF)
    rows = sparql(f"""SELECT DISTINCT ?item WHERE {{
  ?item wdt:P31 wd:Q5 ; wikibase:sitelinks ?sl . FILTER(?sl >= {min_sitelinks})
  {{ VALUES ?c {{ {conv} }} ?item wdt:P1399 ?c }} UNION
  {{ VALUES ?m {{ {mem} }} ?item wdt:P102|wdt:P463 ?m }}
}}""")
    return {qid(b["item"]) for b in rows}


def last_full_month(today: date) -> str:
    return f"{today.year}-{today.month - 1:02d}" if today.month > 1 else f"{today.year - 1}-12"


def fetch_views(month: str, min_views: int) -> dict[str, int]:
    """English Wikipedia page views per title for one month, from Wikimedia's dump.

    Streams pageviews-YYYYMM-user.bz2 (about 4 GB, every wiki) and keeps English
    Wikipedia titles with at least min_views views, without saving the download.
    The result is cached in pipeline/.cache/, so this runs once per month.
    """
    yyyymm = month.replace("-", "")
    path = CACHE / f"pageviews-{yyyymm}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    url = DUMP.format(year=month[:4], month=month, yyyymm=yyyymm)
    print(f"Streaming {url} (about 4 GB; this takes a while)", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    totals: dict[str, int] = defaultdict(int)
    decomp, buf, got, seen_en = bz2.BZ2Decompressor(), b"", 0, False
    with urllib.request.urlopen(request, timeout=120) as response:
        while chunk := response.read(1 << 20):
            got += len(chunk)
            data = b""
            while chunk:  # the file is several bz2 streams back to back
                data += decomp.decompress(chunk)
                chunk = decomp.unused_data if decomp.eof else b""
                if decomp.eof:
                    decomp = bz2.BZ2Decompressor()
            lines = (buf + data).split(b"\n")
            buf = lines.pop()
            for line in lines:
                if line.startswith(b"en.wikipedia "):
                    seen_en = True
                    # wiki, title, page id, access method, monthly total, daily breakdown
                    parts = line.split(b" ", 5)
                    if len(parts) >= 5 and parts[4].isdigit():
                        totals[parts[1].decode("utf-8", "replace")] += int(parts[4])
            if got % (200 << 20) < (1 << 20):
                print(f"  {got / 1e9:.1f} GB read, {len(totals):,} English titles", flush=True)
    views = {t.replace("_", " "): v for t, v in totals.items() if v >= min_views}
    if not seen_en:
        raise RuntimeError("no English Wikipedia lines found; has the dump format changed?")
    CACHE.mkdir(exist_ok=True)
    path.write_text(json.dumps(views), encoding="utf-8")
    print(f"Cached {len(views):,} English titles with {min_views}+ views to {path}", flush=True)
    return views


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-sitelinks", type=int, default=20)
    parser.add_argument("--min-birth-year", type=int, default=1800)
    parser.add_argument("--top", type=int, default=6000, help="keep this many people, by page views")
    parser.add_argument("--month", default=last_full_month(date.today()),
                        help="page-view month, YYYY-MM (default: last full month)")
    parser.add_argument("--out", type=Path, default=ROOT / "site" / "people.json")
    args = parser.parse_args()

    people = fetch_pool(args.min_sitelinks, args.min_birth_year)
    print(f"Pool: {len(people)} people", flush=True)
    for q, field in fetch_fields(args.min_sitelinks, args.min_birth_year).items():
        if q in people:
            people[q]["f"] = field
    for q, manner in fetch_manners(args.min_sitelinks).items():
        if q in people:
            people[q]["v"] = manner
    notorious = fetch_notorious(args.min_sitelinks)
    for q, p in people.items():
        desc = p["d"].lower()
        p["k"] = int(q in notorious or any(w.lower() in desc for w in NOTORIOUS_WORDS))
    views = fetch_views(args.month, min_views=100)
    missing = 0
    for p in people.values():
        if p["w"] in views:
            p["p"] = views[p["w"]]
        else:
            missing += 1

    kept = sorted(people.values(), key=lambda p: p["p"], reverse=True)[:args.top]
    kept.sort(key=lambda p: p["_days"])
    lines = [json.dumps({k: v for k, v in p.items() if not k.startswith("_")}, ensure_ascii=False)
             for p in kept]
    args.out.write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8", newline="\n")
    fields = Counter(p["f"] or "other" for p in kept)
    print(f"Wrote {len(kept)} of {len(people)} people to {args.out}"
          f" (page views missing for {missing}; lowest kept: {min(p['p'] for p in kept):,} views in {args.month})")
    print("Fields:", ", ".join(f"{f} {n}" for f, n in fields.most_common()))
    print("Flagged:", dict(Counter(p["v"] for p in kept if p["v"])), "| notorious:", sum(p["k"] for p in kept))


if __name__ == "__main__":
    main()
