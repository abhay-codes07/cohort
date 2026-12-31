#!/usr/bin/env python3
"""Draws docs/timeline.svg from the committed results: when the worker had each machine paused, in two cuts
taken with one machine paused a second late on purpose, one with the second meeting and one without.
The rows drawn are the first of each kind in results/faults-2.jsonl. usage: figure.py"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(line) for line in open(os.path.join(HERE, "..", "results", "faults-2.jsonl")) if line.strip()]
panels = []
for fault, title in (("paused 1 s late", "With the second meeting: the others stay paused until the late machine is frozen"),
                     ("paused 1 s late, no second meeting", "Without it: the others run again while the late machine still runs")):
    row = next(r for r in rows if r.get("fault") == fault and "timeline" in r)
    start = min(t["stilled_at"] for t in row["timeline"].values())
    bars = {m: ((t["stilled_at"] - start) / 1000, (t["resumed_at"] - start) / 1000) for m, t in row["timeline"].items()}
    panels.append((title, bars, row["overlap_ms"], row["orphan_frames"]))

W, LEFT, RIGHT, ROW, BAR = 860, 64, 24, 26, 12
span = max(end for _, bars, _, _ in panels for _, end in bars.values()) * 1.04
x = lambda ms: LEFT + (W - LEFT - RIGHT) * ms / span
INK, MUTED, GRID, BLUE, FONT = "#191919", "#666666", "#e6e6e6", "#257de0", "font-family='system-ui,Segoe UI,Helvetica,Arial,sans-serif'"
out, y = [], 16
for title, bars, overlap, orphans in panels:
    out.append(f"<text x='{LEFT}' y='{y + 12}' {FONT} font-size='13' font-weight='600' fill='{INK}'>{title}</text>")
    top = y + 44
    for tick in range(0, int(span) + 1, 500):
        out.append(f"<line x1='{x(tick):.1f}' y1='{top}' x2='{x(tick):.1f}' y2='{top + ROW * len(bars)}' stroke='{GRID}'/>")
        out.append(f"<text x='{x(tick):.1f}' y='{top + ROW * len(bars) + 14}' {FONT} font-size='11' fill='{MUTED}' "
                   f"text-anchor='middle'>{tick} ms</text>")
    for k, (name, (a, b)) in enumerate(sorted(bars.items())):
        mid = top + ROW * k + ROW / 2
        out.append(f"<text x='{LEFT - 10}' y='{mid + 4}' {FONT} font-size='12' fill='{INK}' text-anchor='end'>{name}</text>")
        out.append(f"<rect x='{x(a):.1f}' y='{mid - BAR / 2}' width='{max(x(b) - x(a), 2):.1f}' height='{BAR}' rx='3' fill='{BLUE}'>"
                   f"<title>{name}: paused from {a:.0f} ms to {b:.0f} ms</title></rect>")
        out.append(f"<text x='{x(b) + 6:.1f}' y='{mid + 4}' {FONT} font-size='11' fill='{MUTED}'>{b - a:.0f} ms</text>")
    said = (f"all paused at once for {overlap:.0f} ms; {orphans} orphan frames" if overlap >= 0 else
            f"first machine ran again {-overlap:.0f} ms before the last was paused; {orphans} orphan frames counted")
    out.append(f"<text x='{LEFT}' y='{y + 30}' {FONT} font-size='12' fill='{MUTED}'>{said}</text>")
    y = top + ROW * len(bars) + 44
svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {y + 6}' width='{W}' role='img' "
       f"aria-label='When each machine was paused, with and without the second meeting'>"
       f"<rect width='{W}' height='{y + 6}' fill='#ffffff'/>"
       f"<text x='{LEFT}' y='{y - 8}' {FONT} font-size='11' fill='{MUTED}'>"
       f"Blue: the machine is paused, by the worker's log. One machine of the group is paused 1 s late on purpose. Three machines, one laptop, nested virtualization.</text>"
       + "".join(out) + "</svg>\n")
os.makedirs(os.path.join(HERE, "..", "docs"), exist_ok=True)
open(os.path.join(HERE, "..", "docs", "timeline.svg"), "w", newline="\n").write(svg)
print(f"docs/timeline.svg written: {len(panels)} cuts")
