# Lifespan neighbors

Enter a birth date and see:

- your life stats: age, days lived, days and weekends left until a chosen age, and today's share of the days left
- where your age sits among the lifespans of thousands of well-known people, optionally within one field (writing, music, science…)
- your **lifespan neighbors**: the people who died a little younger than you are now, and those who lived a little longer
- **late starters**: people who began, or first broke through with, what they're known for at your age or later

Everything is calculated in the browser, so a visitor's birth date never leaves their device.

## Status

Working prototype: a single static page plus generated data files.

- Hosted preview (private): https://claude.ai/artifact/GUooJqXeinB4Zbn9hDRL5m
- Started from [life-metrics](https://github.com/KGBhoy/life-metrics), which uses the same calendar-day math.

## Layout

| Path | What it is |
|---|---|
| `site/index.html` | The page: plain HTML, CSS and JavaScript, no build step |
| `site/people.json` | Generated lifespan data, one record per line |
| `site/late_starters.csv` | Hand-picked late starters, each with a source and a check result |
| `pipeline/fetch_people.py` | Rebuilds `site/people.json` from Wikidata and Wikipedia page views |
| `pipeline/check_late_starters.py` | Checks each late starter against Wikipedia and Wikidata and fills in sources |
| `pipeline/suggest_late_starters.py` | Suggests new late starters from Wikidata into `data/late_starter_candidates.csv` |

The scripts use only the Python standard library.

## Run it locally

```powershell
python -m http.server 8765 --directory site
```

Then open http://localhost:8765. The page needs a server, not a double-clicked file, because it fetches `people.json`.

Refresh the data:

```powershell
python pipeline/fetch_people.py            # first run each month streams a ~4 GB page-view file (about 20 minutes)
python pipeline/fetch_people.py --top 4000 # keep fewer people
python pipeline/check_late_starters.py     # after editing the late starters
python pipeline/suggest_late_starters.py   # new candidates to review
```

To add a late starter, add a row to `site/late_starters.csv` with name, birth year, event year, what they did, and a field from the list in `fetch_people.py`. Then run the check. Fix or remove any row whose `check` column isn't `ok`.

## Data and its limits

- **Lifespans:** Wikidata, queried through [QLever](https://qlever.dev/wikidata), because the public Wikidata endpoint times out on these queries. The pool is people born in 1800 or later with an English Wikipedia article and at least 20 language editions. The 6,000 with the most English Wikipedia page views over the last 60 days are kept. That ranking favors people English-speaking readers look up, and it moves with the news, such as anniversaries and new films.
- **Fields:** from Wikidata occupations, grouped into 11 broad fields. A person with occupations in several fields gets the one with the most. People with no matching occupation have no field and appear only under "All fields".
- **Sensitive people:** by default the page hides people Wikidata records as dying by suicide, homicide or execution (P1196). It also hides people known mainly for atrocities or violent crime: convicted of murder, war crimes, crimes against humanity, genocide or terrorism (P1399), members of the Nazi Party or SS, or described with words like "serial killer". Visitors can choose to show them. Wikidata's records are incomplete, so some will slip through unflagged.
- **Disputed dates:** when Wikidata lists more than one birth or death date, the pipeline keeps the first.
- **Late starters:** a hand-picked list. Ages are approximate: the year of the event minus the year of birth. The check script links each entry to its Wikipedia article and confirms the birth year and that the event year appears in it. That shows the article mentions the year, not that it supports the exact claim, so a person should still read each source before launch.
- **Suggested late starters:** based on each person's earliest dated "notable work" in Wikidata. That list often holds only someone's most famous works, so an earlier career can hide behind a late date. Treat the suggestions as leads.

## Roadmap

1. **Better data** (in progress)
   - Done: rank by English Wikipedia page views (from Wikimedia's monthly dump), a wider pool, fields and a field filter, hiding notorious people by default, a sourced and checked late-starters list, and suggestions from Wikidata.
   - Next: review the suggested candidates, read each source, and consider ranking by page views across several languages so the list isn't only English readers' favorites.
2. **Website**
   - Move to Astro (static pages).
   - Generate a page for each age, such as "Famous people who died at 49".
   - Make a share-card image for each age.
   - Split the data by age so visitors download a few KB instead of the whole file.
   - Refresh the data monthly with GitHub Actions.
   - Host on Cloudflare Pages or Netlify.
3. **Installable app (PWA)**
   - Home-screen install and offline use.
   - A "today" view with the day's milestone, such as "Today you outlived Mozart".
4. **Native app, if people come back regularly**
   - Wrap the website with Capacitor.
   - Add a home-screen widget and opt-in daily notifications.
   - This version would store birth dates on a server, which means handling consent, unsubscribe and data deletion.

## Tone

This app is about death. Keep notifications opt-in and frame them around what's still ahead, keep violent deaths hidden by default, and make the settings easy to change.
