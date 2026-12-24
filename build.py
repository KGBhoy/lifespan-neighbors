"""Build the website into dist/ from data/, templates/ and assets/.

    python build.py
    SITE_URL=https://example.com python build.py   # public build

SITE_URL is the address the site will live at. It turns on canonical links, share
images and the sitemap, which need full addresses. Without it every page asks
search engines not to index it, so a preview can't end up in search results.
"""
import csv
import json
import os
import re
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
FIRST_PAGE_AGE = 18    # no pages about people who died as children
MIN_PEOPLE = 5         # an age needs this many people to get a page
SHOWN = 60             # most-read people shown as cards on an age page; the rest are a plain list
LAST_BIN = 100         # the chart groups 100 and older
FIELDS = {"writing": "Writing", "music": "Music", "film & TV": "Film & TV",
          "art": "Art & architecture", "science": "Science & philosophy", "sport": "Sport",
          "business": "Business", "politics": "Politics & activism", "religion": "Religion",
          "military": "Military", "exploration": "Exploration"}


def age_parts(born: date, died: date) -> tuple[int, int]:
    """Completed years, and days since the last birthday (Feb 29 counts as Feb 28)."""
    def birthday(year: int) -> date:
        try:
            return born.replace(year=year)
        except ValueError:
            return date(year, 2, 28)
    years = died.year - born.year - (died < birthday(died.year))
    return years, (died - birthday(born.year + years)).days


def load_people() -> list[dict]:
    people = json.loads((ROOT / "data" / "people.json").read_text(encoding="utf-8"))
    for p in people:
        born, died = date.fromisoformat(p["b"]), date.fromisoformat(p["x"])
        p["age"], p["extra"] = age_parts(born, died)
        p["days"] = (died - born).days
        p["d"] = re.sub(r"\s*\((?:born )?\d{3,4}\s*-\s*\d{3,4}\)?…?\s*$", "", p["d"])
        p["d"] = re.sub(r"[\s,;]*\([^)]*…$", "…", p["d"])  # a cut-off "(19…"
        p["url"] = "https://en.wikipedia.org/wiki/" + quote(p["w"].replace(" ", "_"))
        p["hidden"] = bool(p["v"] or p["k"])
        p["tag"] = p["v"] or ("notorious" if p["k"] else "")
        p["field"] = FIELDS.get(p["f"], "")
    return people


def load_late_starters() -> list[dict]:
    """Only entries that passed pipeline/check_late_starters.py."""
    with (ROOT / "data" / "late_starters.csv").open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["check"] == "ok"]
    out = [{"n": r["name"], "a": int(r["event_year"]) - int(r["birth_year"]), "y": int(r["event_year"]),
            "w": r["what"], "f": r["field"], "src": r["source_url"]} for r in rows]
    unknown = {r["f"] for r in out} - set(FIELDS)
    if unknown:
        raise ValueError(f"late_starters.csv has unknown fields: {unknown}")
    return sorted(out, key=lambda r: (r["a"], r["n"]))


def share_image(path: Path, title: str, line: str, bins: list[int], mark: int | None) -> None:
    """A 1200x630 card: title, one line of names, and the lifespan chart."""
    image = Image.new("RGB", (1200, 630), "#101a33")
    draw = ImageDraw.Draw(image)
    bold = str(ROOT / "assets" / "fonts" / "DejaVuSans-Bold.ttf")
    regular = str(ROOT / "assets" / "fonts" / "DejaVuSans.ttf")

    def fit(text: str, font: str, size: int) -> ImageFont.FreeTypeFont:
        while size > 18 and draw.textlength(text, ImageFont.truetype(font, size)) > 1080:
            size -= 2
        return ImageFont.truetype(font, size)

    draw.text((60, 48), "Lifespan neighbors", "#a5afcd", ImageFont.truetype(regular, 26))
    draw.text((60, 92), title, "#eef1fb", fit(title, bold, 62))
    draw.text((60, 184), line, "#a5afcd", fit(line, regular, 30))
    base, height, step, top = 590, 320, 1080 / len(bins), max(bins)
    for i, count in enumerate(bins):
        if count:
            color = "#f2c14e" if mark is None or i > mark else "#ff7d6b" if i == mark else "#5869a5"
            x = 60 + i * step
            draw.rectangle((x, base - max(2, count / top * height), x + step - 2, base), color)
    draw.line((60, base + 1, 1140, base + 1), "#eef1fb", 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, optimize=True)


def main() -> None:
    site_url = os.environ.get("SITE_URL", "").strip().rstrip("/")
    if site_url and not site_url.startswith("https://"):
        raise SystemExit("SITE_URL must start with https://")
    people, late = load_people(), load_late_starters()

    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(ROOT / "assets", DIST / "assets", ignore=shutil.ignore_patterns("fonts"))

    # Data for the interactive page: chart counts, plus one small file per age.
    by_age = defaultdict(list)
    for p in people:
        by_age[p["age"]].append(p)
    counts = {f: [0] * (max(by_age) + 1) for f in ["all", *FIELDS]}
    for p in people:
        counts["all"][p["age"]] += 1
        if p["f"] in FIELDS:
            counts[p["f"]][p["age"]] += 1
    visible = {a: sorted((p for p in ps if not p["hidden"]), key=lambda p: -p["p"]) for a, ps in by_age.items()}
    page_ages = [a for a in sorted(visible) if a >= FIRST_PAGE_AGE and len(visible[a]) >= MIN_PEOPLE]

    def write_json(path: Path, value) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    write_json(DIST / "data" / "site.json", {"counts": counts, "pages": page_ages, "late": late})
    keep = ("n", "d", "b", "x", "f", "p", "days", "extra")

    def compact(p: dict) -> dict:
        """What the browser needs. Left out when empty; "w" only when it isn't the name."""
        return {k: p[k] for k in keep} | {k: p[k] for k in ("e", "tag") if p[k]} | ({"w": p["w"]} if p["w"] != p["n"] else {})

    for a in range(max(by_age) + 1):
        write_json(DIST / "data" / "age" / f"{a}.json", [compact(p) for p in by_age.get(a, [])])

    bins = counts["all"][:LAST_BIN] + [sum(counts["all"][LAST_BIN:])]
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=True, undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True)
    env.filters["num"] = lambda n: f"{n:,}"
    paths: list[str] = []

    def render(template: str, path: str, **values) -> None:
        """path is the public path: "" for home, "died-at/49/" for a folder page."""
        out = DIST / path / "index.html" if not path.endswith(".html") else DIST / path
        out.parent.mkdir(parents=True, exist_ok=True)
        # 404.html is served at any depth, so it alone needs root-relative links.
        base = "/" if path == "404.html" else "../" * path.count("/")
        out.write_text(env.get_template(template).render(
            base=base, home=base or "./", path=path, site_url=site_url, fields=FIELDS, page_ages=page_ages,
            total=len(people), **values), encoding="utf-8", newline="\n")
        if path != "404.html":
            paths.append(path)

    share_image(DIST / "share" / "home.png", "Who are your lifespan neighbors?",
                "Famous lives that ended closest to the age you are now", bins, None)
    render("home.html", "", share="home")
    for i, a in enumerate(page_ages):
        shown = visible[a]
        names = [p["n"] for p in shown[:3]]
        share_image(DIST / "share" / f"{a}.png", f"Famous people who died at {a}", ", ".join(names), bins, min(a, LAST_BIN))
        render("age.html", f"died-at/{a}/", share=str(a), age=a, people=shown[:SHOWN], rest=shown[SHOWN:], count=len(shown),
               hidden=sorted((p for p in by_age[a] if p["hidden"]), key=lambda p: -p["p"]), names=names,
               bins=bins, mark=min(a, LAST_BIN), younger=sum(counts["all"][:a]),
               late=[s for s in late if s["a"] >= a][:4],
               before=page_ages[i - 1] if i else None, after=page_ages[i + 1] if i + 1 < len(page_ages) else None)
    render("late.html", "late-starters/", share="home", late=late)
    render("about.html", "about/", share="home")
    render("404.html", "404.html", share="home")

    robots = "User-agent: *\nAllow: /\n"
    if site_url:
        urls = "".join(f"<url><loc>{site_url}/{p}</loc></url>\n" for p in paths)
        (DIST / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/'
                                          f'schemas/sitemap/0.9">\n{urls}</urlset>\n', encoding="utf-8")
        robots += f"Sitemap: {site_url}/sitemap.xml\n"
    (DIST / "robots.txt").write_text(robots, encoding="utf-8")
    # Cloudflare Pages reads _headers. Nothing on the site loads from anywhere else.
    (DIST / "_headers").write_text(
        "/*\n  Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'\n"
        "  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n", encoding="utf-8")
    size = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file())
    print(f"Built {len(paths)} pages for {len(people):,} people into {DIST} ({size / 1e6:.1f} MB)"
          + ("" if site_url else "; no SITE_URL, so search engines are told not to index it"))


if __name__ == "__main__":
    main()
