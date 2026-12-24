"""Build data/people.json: well-known people with birth and death dates.

1. Wikidata (through the QLever endpoint, since the public endpoint times out on
   these queries): every person born since --min-birth-year who has died, has an
   English Wikipedia article and at least --min-sitelinks language editions.
2. Each person's field (writing, music, sport...) from their occupations.
3. Manner of death, to flag suicides and violent deaths.
4. English Wikipedia page views for one month, the fame ranking, from
   Wikimedia's monthly dump file (streamed, never saved). The counts are cached
   in pipeline/.cache/, so the download happens once per month.
5. Everyone is kept (or the --top people by page views), minus anyone Wikipedia
   lists as living: Wikidata sometimes has a wrong or malicious death date.
6. They are written out, sorted by lifespan.

    python pipeline/fetch_people.py
    python pipeline/fetch_people.py --top 4000 --month 2026-10

Record fields: q Wikidata id, n name, d short description, b/x birth/death date,
f field, v a SENSITIVE_GROUPS label or "", k 1 if known mainly for
atrocities or violent crime, e 1 if a date is uncertain by up to 3 days, p page views (one month),
w English Wikipedia title. Standard library only.
"""
import argparse
import bz2
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(__file__).resolve().parent / ".cache"
QLEVER = "https://qlever.dev/api/wikidata"
DUMP = ("https://dumps.wikimedia.org/other/pageview_complete/monthly/"
        "{year}/{month}/pageviews-{yyyymm}-user.bz2")
USER_AGENT = "lifespan-neighbors-pipeline/0.2 (open-source data script)"
# Wikidata's "manner of death" values that hide someone by default. Many records use a
# narrower value than the main ones, so each is listed. If a person has several,
# the first group here wins.
SENSITIVE_GROUPS = {
    "suicide": "Q10737 Q137216389 Q2746270 Q217327",  # suicide; in battle; forced; suicide attack
    "assisted suicide": "Q689846",
    "execution": "Q8454 Q216169 Q15747939 Q2195495 Q1752350",  # capital punishment; firing squad; shooting; in Japan; summary
    # homicide; murder; deliberate murder; mass murder; lynching; femicide; patricide; regicide; magnicide;
    # Whitechapel murders; terrorist attack; explosive device; extrajudicial killing; targeted killing;
    # enforced disappearance; shot by police; duel
    "homicide": "Q149086 Q132821 Q4676786 Q750215 Q486775 Q1342425 Q10345565 Q1475448 Q9026907 "
                "Q1062923 Q2223653 Q3054261 Q2717573 Q135162 Q1288449 Q111986723 Q191503",
    "killed in battle": "Q18663901",
}
SENSITIVE = {q: label for label, qs in SENSITIVE_GROUPS.items() for q in qs.split()}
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
# Descriptions lead with what someone is known for ("British statesman and writer"),
# which beats counting occupations. The earliest match wins.
ROLE_WORDS = {
    "sport": r"footballer|athlete|boxer|wrestler|racing driver|cricketer|swimmer|cyclist|golfer|mountaineer|"
             r"chess (?:player|grandmaster)|martial artist|bodybuilder|jockey|(?:baseball|basketball|tennis|hockey|soccer|football) (?:player|coach|manager)",
    "film & TV": r"actor|actress|film ?maker|(?:film|television|movie) (?:director|producer)|comedian|(?:television|tv) (?:host|presenter|personality)|screenwriter",
    "music": r"singer|musician|composer|rapper|guitarist|drummer|pianist|songwriter|conductor|bassist|violinist|disc jockey",
    "writing": r"writer|novelist|poet|author|journalist|playwright|dramatist|essayist|cartoonist",
    "art": r"painter|sculptor|architect|photographer|artist|(?:fashion )?designer|illustrator",
    "science": r"scientist|physicist|chemist|mathematician|biologist|philosopher|psychologist|psychiatrist|economist|engineer|inventor|"
               r"physician|astronomer|historian|naturalist|surgeon|nurse|anthropologist|neurologist|geneticist|sociologist|logician",
    "business": r"business ?(?:man|woman|person|magnate)|entrepreneur|industrialist|banker|philanthropist|restaurateur|investor",
    "exploration": r"explorer|astronaut|cosmonaut|aviator|navigator",
    "military": r"general|admiral|army officer|naval officer|military (?:officer|leader|commander|personnel)|field marshal|soldier|fighter pilot|flying ace",
    "religion": r"pope|priest|saint|theologian|evangelist|preacher|nun|guru|rabbi|bishop|cardinal|televangelist|head of the catholic church",
    "politics": r"politician|states(?:man|woman)|president of|prime minister|emperor|empress|king|queen|monarch|tsar|chancellor|dictator|"
                r"revolutionary|diplomat|activist|first lady|prince|princess|duke|duchess|archduke|archduchess|senator|shah|sultan|leader of",
}
ROLES = [(f, re.compile(rf"\b(?:{words})\b", re.I)) for f, words in ROLE_WORDS.items()]
RECENT_DAYS = 90  # skip newer deaths: hoaxes and errors get corrected, and grief is recent
TOP_TO_FIELD = {q: f for f, qs in FIELDS.items() for q in qs}
FIELD_ORDER = list(FIELDS)

PREFIXES = """PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX p: <http://www.wikidata.org/prop/>
PREFIX psv: <http://www.wikidata.org/prop/statement/value/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX schema: <http://schema.org/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
"""


def pool_filter(min_sitelinks: int, min_birth_year: int) -> str:
    return f"""?item wdt:P31 wd:Q5 ; wdt:P569 ?birth ; wdt:P570 ?death ; wikibase:sitelinks ?sl .
  FILTER(?sl >= {min_sitelinks}) FILTER(YEAR(?birth) >= {min_birth_year})
  ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title ."""


def field_from_description(desc: str) -> str:
    # "singer-songwriter and actor" is music: position decides, not field order.
    found = [(m.start(), f) for f, rx in ROLES if (m := rx.search(desc))]
    return min(found)[1] if found else ""


def sparql(query: str, attempts: int = 4) -> list[dict]:
    """Run a query, reusing an answer from the last 24 hours if there is one.

    QLever allows each client 600 s of query time an hour and answers 429 when that
    is used up. Those waits don't count as failed attempts, up to 75 minutes in all.
    """
    path = CACHE / f"sparql-{hashlib.sha256((PREFIXES + query).encode()).hexdigest()[:16]}.json"
    if path.exists() and time.time() - path.stat().st_mtime < 86400:
        return json.loads(path.read_text(encoding="utf-8"))
    url = QLEVER + "?" + urllib.parse.urlencode({"query": PREFIXES + query})
    request = urllib.request.Request(url, headers={
        "Accept": "application/sparql-results+json", "User-Agent": USER_AGENT})
    attempt, give_up = 0, time.time() + 75 * 60
    while True:
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                rows = json.load(response)["results"]["bindings"]
            CACHE.mkdir(exist_ok=True)
            path.write_text(json.dumps(rows), encoding="utf-8")
            return rows
        except (OSError, ValueError) as exc:
            limited = getattr(exc, "code", None) == 429
            attempt += not limited
            if attempt >= attempts or time.time() > give_up:
                raise
            wait = retry_wait(exc, 60) + 5 if limited else 15 * attempt
            print(f"Waiting {wait}s: {exc}", flush=True)
            time.sleep(wait)


def qid(binding: dict) -> str:
    return binding["value"].rsplit("/", 1)[1]


def fetch_pool(min_sitelinks: int, min_birth_year: int) -> dict[str, dict]:
    rows = sparql(f"""SELECT ?item ?label ?desc ?birth ?death ?title WHERE {{
  {pool_filter(min_sitelinks, min_birth_year)}
  # Day precision (11) only: a date known to the year is stored as January 1.
  ?item p:P569/psv:P569 ?bv . ?bv wikibase:timeValue ?birth ; wikibase:timePrecision 11 .
  ?item p:P570/psv:P570 ?dv . ?dv wikibase:timeValue ?death ; wikibase:timePrecision 11 .
  # Optional: many names are now stored only as an all-languages ("mul") label.
  OPTIONAL {{ ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }}
  OPTIONAL {{ ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }}
}}""")
    # Several best-ranked dates mean a dispute. Within 3 days (Marilyn Monroe died
    # on August 4 or 5) keep the earliest and mark it approximate; otherwise leave out.
    dates = defaultdict(set)
    for b in rows:
        dates[qid(b["item"])].add((b["birth"]["value"][:10], b["death"]["value"][:10]))
    rows.sort(key=lambda b: (b["birth"]["value"], b["death"]["value"]))

    def spread(q: str) -> int:
        try:
            return max((date.fromisoformat(max(c)) - date.fromisoformat(min(c))).days for c in zip(*dates[q]))
        except ValueError:
            return 9999
    disputed = {q for q, d in dates.items() if len(d) > 1 and spread(q) > 3}
    print(f"Disputed dates, left out: {len(disputed)}", flush=True)
    newest = date.today() - timedelta(days=RECENT_DAYS)
    people: dict[str, dict] = {}
    for b in rows:
        q = qid(b["item"])
        if q in people or q in disputed:
            continue
        try:
            born = date.fromisoformat(b["birth"]["value"][:10])
            died = date.fromisoformat(b["death"]["value"][:10])
        except (KeyError, ValueError):
            continue
        days = (died - born).days
        if days <= 0 or days > 120 * 366 or died > newest:
            continue
        desc = b.get("desc", {}).get("value", "").replace("–", "-")
        if len(desc) > 90:
            desc = desc[:87].rstrip() + "…"
        title = b["title"]["value"]
        name = b["label"]["value"] if "label" in b else re.sub(r" \([^)]*\)$", "", title)
        people[q] = {"q": q, "n": name, "d": desc, "b": born.isoformat(),
                     "x": died.isoformat(), "f": "", "v": "", "p": 0, "e": int(len(dates[q]) > 1),
                     "w": title, "_days": days}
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


def fetch_manners() -> dict[str, str]:
    values = " ".join(f"wd:{q}" for q in SENSITIVE)
    rows = sparql(f"""SELECT ?item ?m WHERE {{
  VALUES ?m {{ {values} }}
  ?item wdt:P1196 ?m .
}}""")
    order = list(SENSITIVE_GROUPS)
    manners: dict[str, str] = {}
    for b in rows:
        q, label = qid(b["item"]), SENSITIVE[qid(b["m"])]
        if q not in manners or order.index(label) < order.index(manners[q]):
            manners[q] = label
    return manners


def fetch_notorious() -> set[str]:
    conv = " ".join(f"wd:{q}" for q in CONVICTED_OF)
    mem = " ".join(f"wd:{q}" for q in MEMBER_OF)
    rows = sparql(f"""SELECT DISTINCT ?item WHERE {{
  {{ VALUES ?c {{ {conv} }} ?item wdt:P1399 ?c }} UNION
  {{ VALUES ?m {{ {mem} }} ?item wdt:P102|wdt:P463 ?m }}
}}""")
    return {qid(b["item"]) for b in rows}


def retry_wait(exc: Exception, fallback: int) -> int:
    headers = getattr(exc, "headers", None)
    value = (headers and headers.get("Retry-After")) or ""
    return int(value) if value.isdigit() else fallback


def fetch_living(titles: list[str]) -> set[str]:
    """Which of these English Wikipedia articles are in Category:Living people.

    Raises if Wikipedia can't be asked, so an unchecked list is never written.
    """
    path = CACHE / f"living-{date.today().isoformat()}.json"  # progress, so a rerun continues
    known: dict[str, bool] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    todo = [t for t in titles if t not in known]
    CACHE.mkdir(exist_ok=True)
    for i in range(0, len(todo), 50):
        batch = todo[i:i + 50]
        body = urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": "2", "prop": "categories",
            "clcategories": "Category:Living people", "cllimit": "max", "titles": "|".join(batch)}).encode()
        request = urllib.request.Request("https://en.wikipedia.org/w/api.php", data=body, headers={"User-Agent": USER_AGENT})
        failures, give_up = 0, time.time() + 20 * 60
        while True:
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    pages = json.load(response)["query"]["pages"]
                break
            except (OSError, ValueError, KeyError) as exc:
                limited = getattr(exc, "code", None) == 429
                failures += not limited
                if failures >= 5 or time.time() > give_up:
                    raise
                time.sleep(retry_wait(exc, 30) + 2 if limited else 10 * failures)
        living = {page["title"] for page in pages if page.get("categories")}
        known |= {t: t in living for t in batch}
        path.write_text(json.dumps(known), encoding="utf-8")
        if i // 50 % 20 == 0:
            print(f"  living check: {len(known):,} of {len(titles):,}", flush=True)
        time.sleep(1.5)
    return {t for t in titles if known[t]}


def last_full_month(today: date) -> str:
    return f"{today.year}-{today.month - 1:02d}" if today.month > 1 else f"{today.year - 1}-12"


def fetch_views(month: str, wanted: set[str]) -> dict[str, int]:
    """English Wikipedia page views per title for one month, from Wikimedia's dump.

    Streams pageviews-YYYYMM-user.bz2 (about 4 GB, every wiki, sorted by wiki),
    keeping only the wanted titles, and stops after the English section.
    The result is cached in pipeline/.cache/, so this runs once per month.
    """
    yyyymm = month.replace("-", "")
    path = CACHE / f"pageviews-{yyyymm}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    url = DUMP.format(year=month[:4], month=month, yyyymm=yyyymm)
    print(f"Streaming {url} (about 4 GB; this takes a while)", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    totals = {t.replace(" ", "_").encode(): 0 for t in wanted}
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
            in_english = False
            for line in lines:
                if line.startswith(b"en.wikipedia "):
                    seen_en = in_english = True
                    # wiki, title, page id, access method, monthly total, daily breakdown
                    parts = line.split(b" ", 5)
                    if len(parts) >= 5 and parts[1] in totals and parts[4].isdigit():
                        totals[parts[1]] += int(parts[4])
            if seen_en and lines and not in_english:
                break
            if got % (200 << 20) < (1 << 20):
                print(f"  {got / 1e9:.1f} GB read, {sum(v > 0 for v in totals.values()):,} people matched", flush=True)
    views = {t.decode().replace("_", " "): v for t, v in totals.items()}
    if not seen_en:
        raise RuntimeError("no English Wikipedia lines found; has the dump format changed?")
    CACHE.mkdir(exist_ok=True)
    path.write_text(json.dumps(views), encoding="utf-8")
    print(f"Cached {len(views):,} titles to {path}", flush=True)
    return views


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-sitelinks", type=int, default=20)
    parser.add_argument("--min-birth-year", type=int, default=1800)
    parser.add_argument("--top", type=int, help="keep only this many people, by page views (default: everyone)")
    parser.add_argument("--month", default=last_full_month(date.today()),
                        help="page-view month, YYYY-MM (default: last full month)")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "people.json")
    args = parser.parse_args()

    people = fetch_pool(args.min_sitelinks, args.min_birth_year)
    print(f"Pool: {len(people)} people", flush=True)
    for q, field in fetch_fields(args.min_sitelinks, args.min_birth_year).items():
        if q in people:
            people[q]["f"] = field
    for p in people.values():
        p["f"] = field_from_description(p["d"]) or p["f"]
    for q, manner in fetch_manners().items():
        if q in people:
            people[q]["v"] = manner
    notorious = fetch_notorious()
    for q, p in people.items():
        desc = p["d"].lower()
        p["k"] = int(q in notorious or any(w.lower() in desc for w in NOTORIOUS_WORDS))
    views = fetch_views(args.month, {p["w"] for p in people.values()})
    missing = 0
    for p in people.values():
        if p["w"] in views:
            p["p"] = views[p["w"]]
        else:
            missing += 1

    # With --top, take a few spares so the list is still full once the living are removed.
    kept = sorted(people.values(), key=lambda p: p["p"], reverse=True)[:args.top and args.top + 200]
    oldest_alive = f"{date.today().year - 115}"
    # Everyone in the current list passed this check before; ask again only about
    # people who are new or whose dates changed. A full check takes hours.
    passed = set()
    if args.out.exists():
        passed = {(p["q"], p["b"], p["x"]) for p in json.loads(args.out.read_text(encoding="utf-8"))}
    ask = [p["w"] for p in kept if p["b"] >= oldest_alive and (p["q"], p["b"], p["x"]) not in passed]
    print(f"Asking Wikipedia about {len(ask)} new or changed people", flush=True)
    living = fetch_living(ask)
    print(f"Listed as living on Wikipedia, left out: {len(living)}", sorted(living)[:40], flush=True)
    kept = [p for p in kept if p["w"] not in living][:args.top]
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
