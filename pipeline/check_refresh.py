"""Stop a data refresh that changed suspiciously much. Compares data/people.json
with the last committed version; exits 1 if it looks like a bad pull.

    python pipeline/check_refresh.py
"""
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_LEFT = 0.35      # page-view ranks move with the news, but not this much
MIN_FIELD = 0.6      # no field may shrink below this share of its old size

old = json.loads(subprocess.run(["git", "show", "HEAD:data/people.json"], cwd=ROOT,
                                check=True, capture_output=True).stdout.decode("utf-8"))
new = json.loads((ROOT / "data" / "people.json").read_text(encoding="utf-8"))
problems = []
if len(new) < 0.95 * len(old):
    problems.append(f"only {len(new)} people, was {len(old)}")
left = len({p["q"] for p in old} - {p["q"] for p in new}) / len(old)
if left > MAX_LEFT:
    problems.append(f"{left:.0%} of people were replaced")
was, now = Counter(p["f"] for p in old), Counter(p["f"] for p in new)
problems += [f"field {f or 'none'} fell from {n} to {now[f]}" for f, n in was.items() if n >= 100 and now[f] < MIN_FIELD * n]
hid_old, hid_new = (sum(bool(p["v"] or p["k"]) for p in rows) for rows in (old, new))
if hid_new < 0.6 * hid_old:
    problems.append(f"hidden people fell from {hid_old} to {hid_new}")
print(f"{len(new)} people, {left:.0%} replaced, {hid_new} hidden by default")
if problems:
    sys.exit("Refusing this refresh: " + "; ".join(problems))
