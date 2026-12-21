#!/usr/bin/env python3
"""Summarize compiler errors from a failed GitHub Actions run.

Usage: python ci_errors.py RUN_ID [--top N] [--examples N]
Requires an authenticated `gh`.
"""

import argparse
import collections
import os
import re
import subprocess

ap = argparse.ArgumentParser()
ap.add_argument("run")
ap.add_argument("--top", type=int, default=15)
ap.add_argument("--examples", type=int, default=2)
args = ap.parse_args()

p = subprocess.run(
    ["gh", "run", "view", args.run, "--log-failed"],
    capture_output=True, text=True, encoding="utf-8", errors="replace")
if p.returncode != 0:
    raise SystemExit(p.stderr)

os.makedirs("out", exist_ok=True)
with open(f"out/ci-{args.run}.log", "w", encoding="utf-8") as f:
    f.write(p.stdout)

groups = collections.OrderedDict()
for ln in p.stdout.splitlines():
    ln = re.sub(r"^\S+\t\S+\t\S+ ", "", ln)   # GitHub log timestamp prefix
    m = re.search(r"error: (.*)$", ln)
    if not m:
        continue
    key = m.group(1)[:90]
    g = groups.setdefault(key, {"count": 0, "examples": []})
    g["count"] += 1
    loc = ln[:m.start()].strip()
    if loc and len(g["examples"]) < args.examples:
        g["examples"].append(loc[-140:])

for msg, g in sorted(groups.items(), key=lambda kv: -kv[1]["count"])[:args.top]:
    print(f"{g['count']:6d}  {msg}")
    for ex in g["examples"]:
        print(f"          {ex}")
