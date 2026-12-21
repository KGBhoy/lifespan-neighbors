# Lifespan neighbors

Enter a birth date and see:

- your life stats: age, days lived, days and weekends left until a chosen age, and today's share of the days left
- where your age sits among the lifespans of about 3,400 well-known people
- your **lifespan neighbors**: the people who died a little younger than you are now, and those who lived a little longer
- **late starters**: people who began, or first broke through with, what they're known for at your age or later

Everything is calculated in the browser, so a visitor's birth date never leaves their device.

## Status

Working prototype. It's a single static page plus a generated data file.

- Hosted preview (private): https://claude.ai/artifact/GUooJqXeinB4Zbn9hDRL5m
- Started from [life-metrics](https://github.com/KGBhoy/life-metrics), which uses the same calendar-day math.

## Layout

| Path | What it is |
|---|---|
| `site/index.html` | The prototype page: plain HTML, CSS and JavaScript, no build step |
| `site/people.json` | Generated lifespan data, one record per line |
| `pipeline/fetch_people.py` | Rebuilds `site/people.json` from Wikidata (standard library only) |
| `data/late_starters.csv` | Hand-picked late starters; `source_url` still needs filling in |

The page still has its own copy of the late-starters list inside `index.html`. The next step is to have it load `data/late_starters.csv` instead.

## Run it locally

```powershell
python -m http.server 8765 --directory site
```

Then open http://localhost:8765. The page needs a server, not a double-clicked file, because it fetches `people.json`.

Refresh the data:

```powershell
python pipeline/fetch_people.py
python pipeline/fetch_people.py --min-sitelinks 40   # more, less famous people
```

## Data and its limits

- **Lifespans:** Wikidata, queried through [QLever](https://qlever.dev/wikidata), because the public Wikidata endpoint times out on these queries. It includes people born in 1800 or later whose articles exist in at least 55 Wikipedia languages. Counting languages favors European politicians and royalty.
- **Manner of death:** Wikidata's records (P1196) are incomplete. The page hides people recorded as dying by suicide, homicide or execution unless the visitor chooses to show them, so some will slip through unflagged.
- **Disputed dates:** when Wikidata lists more than one birth or death date, the pipeline keeps the first.
- **Late starters:** a list I chose by hand. Ages are approximate: the year of the event minus the year of birth. Every entry needs a source before launch.

## Roadmap

1. **Better data**
   - Rank people by Wikipedia page views instead of language count.
   - Widen and diversify the set of people.
   - Source every late starter, and use Wikidata to suggest new candidates.
   - Add filters by field, such as writers, scientists or athletes.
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
