#!/usr/bin/env python3
"""Summarise the lines `cut.py run --out FILE` wrote: per mode, how many cuts were consistent and how long
machines were held. usage: summary.py FILE [FILE...]"""
import json
import statistics
import sys


def spread(values):
    if not values:
        return "-"
    return f"{min(values):.0f} / {statistics.median(values):.0f} / {max(values):.0f}"


rows = [json.loads(line) for path in sys.argv[1:] for line in open(path) if line.strip()]
modes = []
for row in rows:
    key = row["mode"] + (f" {row['gap_ms']} ms" if "gap_ms" in row else "") + (f", fault: {row['fault']}" if row.get("fault") else "")
    row["key"] = key
    if key not in modes:
        modes.append(key)
print("| mode | cuts | consistent | not judged | orphan frames per inconsistent cut | frames in flight at the cut "
      "(min / median / max) | worker pause ms (min / median / max) | caller-visible hold ms (min / median / max) "
      "| workload's longest silence ms (min / median / max) | all paused at once for ms (min / median / max) "
      "| cuts where a machine ran again before another was paused | frames a second per stream (median) |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|")
for key in modes:
    mine = [r for r in rows if r["key"] == key]
    judged = [r for r in mine if "error" not in r]
    bad = [r["orphan_frames"] for r in judged if not r["consistent"]]
    paused = [v for r in judged for v in r.get("paused_ms", {}).values()]
    api = [r["timing"]["held_api_s"] * 1000 for r in judged if "held_api_s" in r["timing"]]
    flight = [r["in_flight"] for r in judged if "in_flight" in r]
    stall = [v for r in judged for v in r.get("stall_ms", {}).values()]
    over = [r["overlap_ms"] for r in judged if r.get("overlap_ms") is not None]
    apart = f"{sum(1 for v in over if v < 0)} of {len(over)}" if over else "-"
    rates = [r["rate_fps"]["median"] for r in judged if r.get("rate_fps")]
    print(f"| {key} | {len(mine)} | {sum(r['consistent'] for r in judged)} | {len(mine) - len(judged)} | "
          f"{(str(min(bad)) + ' to ' + str(max(bad))) if bad else '-'} | {spread(flight)} | {spread(paused)} | "
          f"{spread(api)} | {spread(stall)} | {spread(over)} | {apart} | {spread(rates).split(' / ')[1] if rates else '-'} |")
