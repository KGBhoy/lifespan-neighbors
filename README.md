# Lifespan neighbors

Enter a birth date and see:

- your life stats: age, days lived, days and weekends left until a chosen age, and today's share of the days left
- where your age sits among the lifespans of thousands of well-known people, optionally within one field (writing, music, science…)
- your **lifespan neighbors**: the people who died a little younger than you are now, and those who lived a little longer
- **late starters** (shown first; tabs switch to the neighbors): people who began, or first broke through with, what they're known for at your age or later

Everything is calculated in the browser, so a visitor's birth date never leaves their device.

## Status

A static website, built by one Python script. Not public yet.

- An earlier prototype is on a private preview page: https://claude.ai/artifact/GUooJqXeinB4Zbn9hDRL5m
- Started from [life-metrics](https://github.com/KGBhoy/life-metrics), which uses the same calendar-day math.

## Layout

| Path | What it is |
|---|---|
| `build.py` | Builds the whole site into `dist/` (not committed) |
| `templates/` | Page templates: home, one page per age, late starters, about, 404 |
| `assets/` | Stylesheet, browser script, icon, and the DejaVu fonts used to draw share images |
| `data/people.json` | Generated lifespan data, one record per line |
| `data/late_starters.csv` | Hand-picked late starters, each with a source and a check result |
| `pipeline/fetch_people.py` | Rebuilds `data/people.json` from Wikidata and Wikipedia page views |
| `pipeline/check_refresh.py` | Stops a refresh that changed suspiciously much |
| `pipeline/check_late_starters.py` | Checks each late starter against Wikipedia and Wikidata and fills in sources |
| `pipeline/suggest_late_starters.py` | Suggests new late starters from Wikidata into `data/late_starter_candidates.csv` |
| `tests/` | Checks on the data, the links and the built pages |
| `.github/workflows/` | Tests on every push, and the monthly data refresh |

The build needs Jinja2 and Pillow. The pipeline uses only the Python standard library.

## Run it locally

```powershell
python -m pip install -r requirements.txt
python build.py
python -m http.server 8766 --bind 127.0.0.1 --directory dist
```

Then open http://localhost:8766. Run the tests with `python -m unittest discover tests`.

Refresh the data:

```powershell
python pipeline/fetch_people.py            # first run each month streams part of a ~4 GB page-view file
python pipeline/fetch_people.py --top 4000 # keep fewer people
python pipeline/check_late_starters.py     # after editing the late starters
python pipeline/suggest_late_starters.py   # new candidates to review
```

To add a late starter, add a row to `data/late_starters.csv` with name, birth year, event year, what they did, and a field from the list in `fetch_people.py`. Then run the check. The site shows only rows whose `check` column is `ok`.

## Put it online (Cloudflare Pages)

1. In Cloudflare, create a Pages project connected to this repository, with `main` as the production branch.
2. Build command: `python build.py`. Output directory: `dist`. Cloudflare installs `requirements.txt` itself.
3. For **production only**, set the variable `SITE_URL` to the site's address, such as `https://example.com`. It turns on canonical links, share images and the sitemap. Builds without it ask search engines not to index them, so previews stay out of search results.

After that, each commit to `main` rebuilds the site, including the monthly data refresh.

## Data and its limits

- **Lifespans:** Wikidata, queried through [QLever](https://qlever.dev/wikidata), because the public Wikidata endpoint times out on these queries. The pool is people born in 1800 or later with an English Wikipedia article and at least 20 language editions. Everyone who qualifies is kept, about 27,600 people. English Wikipedia page views in the last full month decide who is shown first. That ranking favors people English-speaking readers look up, and it moves with the news, such as anniversaries and new films.
- **Dates:** only birth and death dates known to the day are used. That leaves out some very well-known people, such as Harriet Tubman. If Wikidata lists several dates within 3 days of each other, the earliest is used and shown as "about". If they are further apart, the person is left out.
- **Recent deaths:** deaths in the last 90 days are left out. Anyone Wikipedia lists as living is removed too, because Wikidata sometimes has a wrong or malicious death date. If Wikipedia can't be asked, the refresh stops. Only new or changed people are checked each month, because checking everyone takes hours.
- **Fields:** 11 broad ones, taken from the first role in a person's short Wikidata description, such as "British statesman and writer". If that names no known role, the field with the most of their Wikidata occupations is used. People with neither have no field and appear only under "All fields".
- **Sensitive people:** by default the page hides people Wikidata records as dying by suicide, homicide, execution or in battle (P1196, including narrower values such as lynching). It also hides people known mainly for atrocities or violent crime: convicted of murder, war crimes, crimes against humanity, genocide or terrorism (P1399), members of the Nazi Party or SS, or described with words like "serial killer". Visitors can choose to show them. Wikidata's records are incomplete, so some will slip through unflagged.
- **Late starters:** a hand-picked list. Ages are approximate: the year of the event minus the year of birth. The check script links each entry to its Wikipedia article and confirms the birth year and that the event year appears in it. That shows the article mentions the year, not that it supports the exact claim, so a person should still read each source before launch.
- **Suggested late starters:** based on each person's earliest dated "notable work" in Wikidata. That list often holds only someone's most famous works, so an earlier career can hide behind a late date. Treat the suggestions as leads.

## Roadmap

1. **Better data**
   - Done: rank by English Wikipedia page views (from Wikimedia's monthly dump), a wider pool, fields and a field filter, hiding notorious people by default, a sourced and checked late-starters list, and suggestions from Wikidata.
   - Next: review the suggested candidates, read each source, and consider ranking by page views across several languages so the list isn't only English readers' favorites.
2. **Website** (in progress)
   - Done: static pages built with Python, a page and share image per age, data split by age, tests, and a monthly refresh workflow.
   - Next: connect Cloudflare Pages, choose a domain, and decide on privacy-friendly analytics.
3. **Installable app (PWA)**
   - Home-screen install and offline use.
   - A "today" view with the day's milestone, such as "Today you outlived Mozart".
4. **Native app, if people come back regularly**
   - Wrap the website with Capacitor.
   - Add a home-screen widget and opt-in daily notifications.
   - This version would store birth dates on a server, which means handling consent, unsubscribe and data deletion.

## Tone

This app is about death. Keep notifications opt-in and frame them around what's still ahead, keep violent deaths hidden by default, and make the settings easy to change.
