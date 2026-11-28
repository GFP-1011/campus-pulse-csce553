#!/usr/bin/env python3
"""LaTeX table for Section 7 from m6/results/reads*/ (read_paths.py output)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES, TAB = ROOT / "m6/results", ROOT / "m6/report/tables"
KINDS = [("author", "One author's posts", "1 shard, 1 trip"),
         ("people", "People search", "directory, 1 trip"),
         ("global", "Global newest posts", "scatter to 2"),
         ("search", "Post search", "scatter to 2"),
         ("home", "Home feed", "2 sequential trips")]


def load(d, k, c):
    p = RES / d / f"{k}-c{c}.json"
    return json.loads(p.read_text()) if p.exists() else None


lines = [r"\begin{tabular}{@{}llrrrrrr@{}}", r"\toprule",
         r" & & \multicolumn{2}{c}{c=1} & \multicolumn{2}{c}{c=8} & \multicolumn{2}{c}{c=32} \\",
         r"\cmidrule(lr){3-4}\cmidrule(lr){5-6}\cmidrule(lr){7-8}",
         r"Path & Shards asked & p50 & req/s & p50 & req/s & p50 & req/s \\", r"\midrule"]
for k, name, how in KINDS:
    cells = []
    for c in (1, 8, 32):
        r = load("reads", k, c)
        cells += [f"{r['p50_ms']:.0f}", f"{r['rps']:.0f}"] if r else ["--", "--"]
    lines.append(f"{name} & {how} & " + " & ".join(cells) + r" \\")
lines.append(r"\midrule")
for k, name in [("global", "Global (v1: BEGIN/SET/SELECT/COMMIT)"), ("search", "Search (v1)"), ("people", "People (v1)")]:
    cells = []
    for c in (1, 8, 32):
        r = load("reads-v1-4rtt", k, c)
        cells += [f"{r['p50_ms']:.0f}", f"{r['rps']:.0f}"] if r else ["--", "--"]
    lines.append(f"\\textcolor{{black!55}}{{{name}}} & 4 trips & " + " & ".join(cells) + r" \\")
lines += [r"\bottomrule", r"\end{tabular}"]
TAB.mkdir(exist_ok=True)
(TAB / "reads.tex").write_text("\n".join(lines) + "\n")
print((TAB / "reads.tex").read_text())
