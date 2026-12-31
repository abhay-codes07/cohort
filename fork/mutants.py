#!/usr/bin/env python3
"""Breaks the fork's rules one at a time and asks whether its tests notice.

Each mutant is one small change to the source that removes one thing the group capture promises. The tests of
the crate are then run: a mutant is *killed* when they fail, and *survives* when they pass, which would mean a
promise nothing tests. The source is put back after each. Nothing here touches a running cluster.

usage: mutants.py [SOURCE_DIR=~/virtax-src] [--only cluster|worker] [--name MUTANT] [--out FILE]
Slow: every mutant compiles the crate's tests again."""
import json
import os
import subprocess
import sys
import time

SRC = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "~/virtax-src")
ONLY = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
OUT = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
NAME = sys.argv[sys.argv.index("--name") + 1] if "--name" in sys.argv else None

CLUSTER = ["cargo", "test", "-j2", "-p", "virtax-cluster", "--lib", "--", "together_tests"]
REPLAY = ["cargo", "test", "-j2", "-p", "virtax-cluster", "--test", "sixteenth_replay"]
WORKER = ["cargo", "test", "-j2", "-p", "virtax-worker", "--bin", "virtax-worker", "--", "work::together"]
TOGETHER = "cluster/src/apply/together.rs"
APPLY = "cluster/src/apply.rs"
MEET = "worker/bin/src/work/together.rs"

# (name, what promise it breaks, crate, file, text to find, text to put, the tests that must fail)
MUTANTS = [
    ("ready-alone", "a point of a group becomes ready without the others", "cluster", TOGETHER,
     "could.contains(other.as_str()) || points.get(other).is_some_and(|other| other.ready)",
     "could.contains(other.as_str()) || points.get(other).is_some()", CLUSTER),
    ("ready-alone-2", "a point of a group is made ready by the path for points captured alone", "cluster", APPLY,
     "            !known.together.is_empty()\n                || known.disks",
     "            known.disks", CLUSTER),
    ("no-fail-together", "a failed point of a group leaves the others waiting", "cluster", TOGETHER,
     "    for id in failed {\n        fail_point(state, &id, String::from(FAILED_TOGETHER));\n    }",
     "    let _ = failed;", CLUSTER),
    ("gone-is-not-failed", "a point of a group removed before they are ready leaves the others waiting", "cluster",
     TOGETHER, ".any(|other| points.get(other).is_none_or(|other| other.failed.is_some()))",
     ".any(|other| points.get(other).is_some_and(|other| other.failed.is_some()))", CLUSTER),
    ("no-rollback", "a capture refused half way leaves the points made before it", "cluster", TOGETHER,
     "            *state = before;\n            return Err(refusal);", "            return Err(refusal);", CLUSTER),
    ("one-machine", "a group of one machine is taken", "cluster", TOGETHER,
     "if change.captures.len() < 2 {", "if change.captures.is_empty() {", CLUSTER),
    ("twice", "a machine named twice is taken", "cluster", TOGETHER,
     "if !machines.insert(capture.machine.as_str()) {", "if !machines.insert(capture.machine.as_str()) && false {",
     CLUSTER),
    ("two-workers", "machines on different workers are taken as one group", "cluster", TOGETHER,
     "if *worker.get_or_insert(on) != on {", "if *worker.get_or_insert(on) != on && false {", CLUSTER),
    ("any-worker-says-apart", "a worker fails a group whose machines it does not run", "cluster", TOGETHER,
     ".is_none_or(|machine| machine.on.as_deref().is_none_or(|on| on == by))",
     ".is_none_or(|machine| machine.on.as_deref().is_none_or(|_| true))", CLUSTER),
    ("apart-of-a-ready-point", "a worker's late word fails points that are ready", "cluster", TOGETHER,
     ".filter(|point| !point.ready && point.failed.is_none() && !point.together.is_empty())",
     ".filter(|point| point.failed.is_none() && !point.together.is_empty())", CLUSTER),
    ("no-names", "the points of a group do not name each other", "cluster", TOGETHER,
     "state.update::<Points, _>(id, |point| point.together.clone_from(&ids));", "", CLUSTER),
    ("below-sixteen", "the change is applied below rules 16, where older builds do not know it", "cluster", APPLY,
     "        Change::CaptureTogether(change) => match crate::rules::sixteenth(state) {",
     "        Change::CaptureTogether(change) => match true {", CLUSTER),
    ("below-sixteen-replay", "the same, against the logs written by stock 0.1.27", "cluster", APPLY,
     "        Change::CaptureTogether(change) => match crate::rules::sixteenth(state) {",
     "        Change::CaptureTogether(change) => match true {", REPLAY),
    ("apart-below-sixteen", "the worker's word is taken below rules 16", "cluster", APPLY,
     "Some(Reported::Apart(apart)) if crate::rules::sixteenth(state) => {",
     "Some(Reported::Apart(apart)) if true => {", CLUSTER),
    ("meeting-of-one", "a work goes on before the others came", "worker", MEET,
     "if together.iter().all(|other| meeting.came.contains(other)) {",
     "if together.iter().any(|other| meeting.came.contains(other)) {", WORKER),
    ("late-is-fine", "a meeting that not all reached in time still lets its works go on", "worker", MEET,
     "                        meeting.ended.send_replace(Some(false));\n                        false",
     "                        meeting.ended.send_replace(Some(true));\n                        true", WORKER),
    ("joins-an-ended-meeting", "a work that comes after the others met goes on alone, at another instant",
     "worker", MEET, "if meeting.ended.borrow().is_some() {", "if false {", WORKER),
    ("deaf-to-the-cluster", "a work waits out its time for a group the cluster has failed", "worker", MEET,
     "            () = broken => bail!(", "            () = async { broken.await; std::future::pending::<()>().await } => bail!(",
     WORKER),
]


def run(cmd):
    env = dict(os.environ, CARGO_INCREMENTAL=os.environ.get("CARGO_INCREMENTAL", "1"))
    t = time.monotonic()
    p = subprocess.run(cmd, cwd=SRC, env=env, capture_output=True, text=True)
    out = p.stdout + p.stderr
    built = "error: could not compile" not in out and "error[E" not in out
    failed = [line.split()[1] for line in out.splitlines() if line.startswith("test ") and line.endswith("FAILED")]
    return p.returncode, built, failed, round(time.monotonic() - t), out[-600:]


results = []
for crate, cmd in (("cluster", CLUSTER), ("cluster", REPLAY), ("worker", WORKER)):
    if (ONLY and crate != ONLY) or (NAME and cmd not in [m[6] for m in MUTANTS if m[0] == NAME]):
        continue
    code, built, failed, took, _ = run(cmd)
    print(json.dumps({"mutant": None, "tests": " ".join(cmd[cmd.index("-p"):]), "passes_unchanged": code == 0,
                      "s": took}), flush=True)
    if code != 0:
        sys.exit(f"the tests do not pass on the unchanged source: {failed}")
for name, breaks, crate, path, find, put, cmd in MUTANTS:
    if (ONLY and crate != ONLY) or (NAME and name != NAME):
        continue
    full = os.path.join(SRC, path)
    text = open(full, newline="").read()
    if text.count(find) != 1:
        results.append({"mutant": name, "error": f"its place was found {text.count(find)} times, not once"})
        print(json.dumps(results[-1]), flush=True)
        continue
    try:
        open(full, "w", newline="").write(text.replace(find, put))
        code, built, failed, took, tail = run(cmd)
    finally:
        open(full, "w", newline="").write(text)
    r = {"mutant": name, "breaks": breaks, "file": path, "built": built,
         "killed": built and code != 0 and bool(failed), "failed_tests": len(failed),
         "first": failed[0].split("::")[-1] if failed else None, "s": took}
    if not r["killed"]:
        r["exit"], r["tail"] = code, tail  # why: the tests passed, or the run ended some other way
    results.append(r)
    print(json.dumps(r), flush=True)
killed = sum(1 for r in results if r.get("killed"))
summary = {"mutants": len(results), "killed": killed,
           "survived": [r["mutant"] for r in results if "killed" in r and r["built"] and not r["killed"]],
           "did_not_build": [r["mutant"] for r in results if r.get("built") is False],
           "errors": [r["mutant"] for r in results if "error" in r]}
print(json.dumps(summary))
if OUT:
    with open(OUT, "w") as f:
        for r in results + [summary]:
            f.write(json.dumps(r) + "\n")
