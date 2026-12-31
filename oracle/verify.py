#!/usr/bin/env python3
"""Works every verdict in the committed results out again, from the counters read from the points.

For each cut in results/*.jsonl: applies the oracle's rule to the stored counters and compares what it finds
with the verdict and the orphan frames that were recorded when the cut was taken. Then prints the table the
README shows. Needs no cluster. Exits 1 on any difference, on a row with no counters, and on a capture
together (taken with no fault put in) that has orphan frames or whose machines the worker's log does not show
all paused at once.

usage: verify.py [FILE...]      (default: results/*.jsonl beside this script's parent)"""
import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cut import check, overlap_ms  # noqa: E402

files = sys.argv[1:] or sorted(glob.glob(os.path.join(HERE, "..", "results", "*.jsonl")))
if not files:
    sys.exit("no results to verify")
wrong, judged, errors = [], 0, 0
for path in files:
    for n, line in enumerate(open(path), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        where = f"{os.path.basename(path)}:{n}"
        if "error" in row:
            errors += 1
            continue
        if "counters" not in row:
            wrong.append(f"{where}: no counters to work the verdict out from")
            continue
        orphans, unsure = check(row["counters"])
        if unsure:
            wrong.append(f"{where}: recorded as judged, but {unsure} count different lives")
        elif orphans != row["orphans"] or (not orphans) != row["consistent"]:
            wrong.append(f"{where}: recorded {row['orphans']}, worked out {orphans}")
        elif sum(orphans.values()) != row["orphan_frames"]:
            wrong.append(f"{where}: recorded {row['orphan_frames']} orphan frames, worked out {sum(orphans.values())}")
        if overlap_ms(row.get("timeline")) != row.get("overlap_ms"):
            wrong.append(f"{where}: recorded an overlap of {row.get('overlap_ms')} ms, worked out "
                         f"{overlap_ms(row.get('timeline'))}")
        if row["mode"] == "together" and row.get("fault") is None:
            # what the group capture promises, on the worker's own clock: all were paused at once
            if not row["consistent"]:
                wrong.append(f"{where}: a capture together with orphan frames")
            if row.get("overlap_ms") is not None and row["overlap_ms"] < 0:
                wrong.append(f"{where}: a capture together whose machines were not all paused at once")
        judged += 1
for w in wrong:
    print("WRONG", w, flush=True)
print(f"{judged} cuts worked out again from their counters in {len(files)} files, {errors} rows recorded as "
      f"not judged, {len(wrong)} differences\n", flush=True)
for path in files:
    print(f"### {os.path.basename(path)}\n", flush=True)
    subprocess.run([sys.executable, os.path.join(HERE, "summary.py"), path], check=True)
    print(flush=True)
sys.exit(1 if wrong else 0)
