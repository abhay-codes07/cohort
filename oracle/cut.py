#!/usr/bin/env python3
"""cut oracle: take a cut of a group of machines, then prove from the points alone whether it is consistent.

  cut.py setup  [--n 3] [--rate 2000]      make a network and N machines that run workload/chatter.py
  cut.py run    --mode MODE [--trials 5]   take cuts, start every point on a separate network, check them
  cut.py status                            print each live node's counters
  cut.py teardown                          remove everything setup and run made

Modes on stock virtax, through the public CLI:
  one-by-one   capture a member, wait for its point, then the next: the loop a script would write
  sequential   send the captures one after another without waiting, while all members run
  parallel     send every capture at once while all members run
  pause-all    pause every member, capture every member, wait for the points, resume every member

Mode on the fork (rules 16):
  together     one `vx machine capture-together`: the cluster applies it whole, the worker holds them all

A cut is consistent when, for every ordered pair (i, j), the point of j has not
received more frames from i than the point of i had decided to send to j.
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vxq import VxError, exec_in, vx, vxj  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.expanduser("~/.cohort-state.json")
IMAGE = "docker.io/library/python:3.12-alpine"
PORT = 9000
WAIT_RUN = "while [ ! -f /run.sh ]; do sleep 0.2; done; exec sh /run.sh"
pool = ThreadPoolExecutor(16)


def load():
    with open(STATE) as f:
        return json.load(f)


def save(s):
    with open(STATE, "w") as f:
        json.dump(s, f, indent=1)


def node_state(machine, path="/"):
    out, _, _ = exec_in(machine, "wget", "-qO-", f"http://127.0.0.1:{PORT + 1}{path}")
    return json.loads(out)


def each(fn, items):
    return list(pool.map(fn, items))


# ---- setup ----------------------------------------------------------------
def setup(a):
    # A member whose workload does not come up (seen on slow nested hosts) spoils the group, since its
    # peers hold its address: remove the group and make it again rather than cut a group that is not whole.
    for attempt in range(1, a.tries + 1):
        if setup_once(a):
            return
        print(json.dumps({"setup": "failed", "attempt": attempt}), flush=True)
        import subprocess
        subprocess.run(["bash", os.path.join(HERE, "purge.sh")], capture_output=True)
    sys.exit(f"the workload did not come up in {a.tries} tries")


def setup_once(a):
    tag = f"cohort-{int(time.time()) % 100000}"
    net = vxj("network", "create", "--name", tag)[0]["id"]
    vnet = vxj("network", "create", "--name", tag + "-verify")[0]["id"]
    img = vxj("disk", "from-image", IMAGE, "--name", tag + "-img")[0]["id"]
    vx("disk", "wait", img, timeout=600)
    s = {"tag": tag, "net": net, "vnet": vnet, "img": img, "members": [], "points": [], "rate": a.rate}
    save(s)

    def make(i):
        name = f"n{i}"
        boot = vxj("disk", "copy", img, "--name", f"{tag}-{name}")[0]["id"]
        vx("disk", "wait", boot)
        m = vxj("machine", "create", boot, "--name", f"{tag}-{name}", "--cpus", "1", "--memory", "256M",
                "--net", f"eth0={net}", "--wait", "--", "sh", "-c", WAIT_RUN)[0]
        addr = next(d["address"] for d in m["shape"]["devices"] if d["kind"] == "net")
        return {"name": name, "id": m["id"], "boot": boot, "addr": addr}

    s["members"] = [make(i) for i in range(a.n)]
    save(s)
    with open(os.path.join(HERE, "..", "workload", "chatter.py"), "rb") as f:
        chatter = f.read()

    def start(m):
        peers = " ".join(f"{p['name']}={p['addr']}" for p in s["members"] if p["id"] != m["id"])
        run = (f"python3 -u /chatter.py {m['name']} {PORT} {a.rate} {peers} >>/chatter.log 2>&1\n"
               "echo \"chatter exited $?\" >>/chatter.log\nexec sleep 1000000\n").encode()
        exec_in(m["id"], "sh", "-c", "cat > /chatter.py", input=chatter)
        exec_in(m["id"], "sh", "-c", "cat > /run.tmp && mv /run.tmp /run.sh", input=run)

    each(start, s["members"])
    deadline = time.time() + 60
    while True:
        try:
            st = each(lambda m: node_state(m["id"]), s["members"])
            if all(min(x["recv"].values()) > 100 for x in st):
                break
        except (VxError, ValueError):
            pass
        if time.time() > deadline:
            return False
        time.sleep(0.5)
    print(json.dumps({"setup": tag, "members": [(m["name"], m["id"], m["addr"]) for m in s["members"]]}))
    return True


# ---- taking a cut -----------------------------------------------------------
def capture(m, label):
    p, dt = vxj("machine", "capture", m["id"], "--name", label)
    return {"member": m["name"], "point": p["id"], "disk": p["disks"][0]["disk"], "call_s": dt}


def take(s, mode, label):
    ms = s["members"]
    t = {}
    t0 = time.monotonic()
    if mode == "one-by-one":
        pts = []
        for m in ms:
            pts.append(capture(m, label))
            vx("point", "wait", pts[-1]["point"])
    elif mode == "sequential":
        pts = [capture(m, label) for m in ms]
    elif mode == "parallel":
        pts = each(lambda m: capture(m, label), ms)
    elif mode == "pause-all":
        each(lambda m: vx("machine", "pause", m["id"], "--wait"), ms)
        t["paused_s"] = time.monotonic() - t0
        pts = each(lambda m: capture(m, label), ms)
        t["captured_s"] = time.monotonic() - t0
        each(lambda p: vx("point", "wait", p["point"]), pts)
        t["ready_s"] = time.monotonic() - t0
        each(lambda m: vx("machine", "resume", m["id"], "--wait"), ms)
    elif mode == "together":
        got, dt = vxj("machine", "capture-together", *[m["id"] for m in ms], "--name", label)
        by = {p["of"]: p for p in got}
        pts = [{"member": m["name"], "point": by[m["id"]]["id"], "disk": by[m["id"]]["disks"][0]["disk"],
                "call_s": dt} for m in ms]
    else:
        sys.exit(f"unknown mode {mode}")
    t["calls_s"] = time.monotonic() - t0
    each(lambda p: vx("point", "wait", p["point"]), pts)
    t["total_s"] = time.monotonic() - t0
    return pts, t


# ---- checking a cut from its points alone ------------------------------------
def revive(s, p, label):
    disk = vxj("disk", "copy", p["disk"], "--name", label)[0]["id"]
    vx("disk", "wait", disk)
    m = vxj("machine", "create", disk, "--point", p["point"], "--name", label,
            "--net", f"eth0={s['vnet']}", "--wait")[0]
    st = None
    for _ in range(40):
        try:
            st = node_state(m["id"])
            if st["frozen"]:
                break
        except (VxError, ValueError):
            pass
        time.sleep(0.1)
    vx("machine", "stop", m["id"], "--force", "--wait", check=False)
    vx("machine", "remove", m["id"], "--disks", "boot", check=False)
    return st


def check(states):
    """states: member name -> counters read from that member's point. Returns the orphan frames per pair."""
    bad = {}
    for j, sj in states.items():
        for i, got in sj["recv"].items():
            sent = states[i]["sent"][j]
            if got > sent:
                bad[f"{i}->{j}"] = got - sent
    return bad


def run(a):
    s = load()
    if len(s["members"]) < 2:
        sys.exit("no group to cut: setup has not finished with at least two members")
    results = []
    for k in range(a.trials):
        label = f"{s['tag']}-{a.mode}-{k}"
        each(lambda m: node_state(m["id"], "/stall-reset"), s["members"])
        before = {m["name"]: node_state(m["id"]) for m in s["members"]}
        pts, timing = take(s, a.mode, label)
        s["points"] += [p["point"] for p in pts]
        save(s)
        time.sleep(0.3)
        after = {m["name"]: node_state(m["id"]) for m in s["members"]}
        got = each(lambda p: revive(s, p, f"{label}-{p['member']}"), pts)
        states = {p["member"]: g for p, g in zip(pts, got)}
        if any(g is None or not g["frozen"] for g in got):
            r = {"trial": k, "mode": a.mode, "error": "a point did not start, or did not see it was restored"}
        else:
            orphans = check(states)
            r = {
                "trial": k, "mode": a.mode, "consistent": not orphans, "orphans": orphans,
                "orphan_frames": sum(orphans.values()),
                "timing": {x: round(v, 3) for x, v in timing.items()},
                "stall_ms": {n: round(after[n]["max_stall_ms"], 1) for n in after},
                "live_resets": sum(sum(after[n]["resets"].values()) - sum(before[n]["resets"].values()) for n in after),
                "live_gaps": sum(sum(after[n]["gaps"].values()) - sum(before[n]["gaps"].values()) for n in after),
            }
        print(json.dumps(r), flush=True)
        results.append(r)
        if not a.keep:
            each(lambda p: vx("point", "remove", p["point"], check=False), pts)
    ok = sum(1 for r in results if r.get("consistent"))
    print(json.dumps({"mode": a.mode, "trials": len(results), "consistent": ok,
                      "inconsistent": sum(1 for r in results if r.get("consistent") is False),
                      "errors": sum(1 for r in results if "error" in r)}))
    if a.out:
        with open(a.out, "a") as f:
            for r in results:
                f.write(json.dumps(r) + "\n")


def abandon(a):
    """The caller of a pause-all cut dies after it has paused the group. What does the cluster do?"""
    s = load()
    each(lambda m: vx("machine", "pause", m["id"], "--wait"), s["members"])
    if a.after == "capture":
        pts = each(lambda m: capture(m, f"{s['tag']}-abandoned"), s["members"])
        s["points"] += [p["point"] for p in pts]
        save(s)
    t0 = time.monotonic()
    # from here the caller is gone: nothing below changes anything, it only watches
    seen = []
    while time.monotonic() - t0 < a.watch:
        time.sleep(a.watch / 6)
        phases = each(lambda m: vxj("machine", "get", m["id"])[0]["phase"], s["members"])
        seen.append({"after_s": round(time.monotonic() - t0, 1), "phases": phases})
    still = sum(1 for p in seen[-1]["phases"] if p == "paused")
    print(json.dumps({"abandoned_after": a.after, "watched_s": a.watch, "members": len(s["members"]),
                      "still_paused": still, "timeline": seen}))
    each(lambda m: vx("machine", "resume", m["id"], "--wait", check=False), s["members"])


def broken(a):
    """A capture-together while one of its machines is force-stopped, the stop sent at several moments
    around the ask: is the outcome all or nothing every time, and is any machine left held?"""
    import threading
    s = load()
    ms = s["members"]
    for delay in a.delays:
        first = vxj("machine", "get", ms[0]["id"])[0]
        if (first["phase"], first["wanted"]) != ("running", "running"):
            vx("machine", "stop", ms[0]["id"], "--force", "--wait", check=False)
            vx("machine", "start", ms[0]["id"], "--wait")
            time.sleep(4)
        killer = threading.Timer(max(delay, 0) / 1000, lambda: vx("machine", "stop", ms[0]["id"], "--force", check=False))
        if delay < 0:
            vx("machine", "stop", ms[0]["id"], "--force", check=False)
        else:
            killer.start()
        t0 = time.monotonic()
        try:
            got, _ = vxj("machine", "capture-together", *[m["id"] for m in ms], "--name", f"{s['tag']}-broken")
        except VxError as e:
            killer.cancel()
            pts = vxj("point", "list")[0]["points"]
            made = [p for p in pts if p.get("name") == f"{s['tag']}-broken" and p["id"] not in s["points"]]
            print(json.dumps({"stop_at_ms": delay, "ask": "refused", "why": str(e)[-160:].strip(),
                              "points_made": len(made), "all_or_nothing": not made}), flush=True)
            continue
        killer.join()
        ids = [p["id"] for p in got]
        s["points"] += ids
        save(s)
        seen, pts = None, []
        while time.monotonic() - t0 < a.watch:
            pts = each(lambda i: vxj("point", "get", i)[0], ids)
            seen = [("ready" if p.get("ready") else "failed" if p.get("failed") else "waiting") for p in pts]
            if "waiting" not in seen:
                break
            time.sleep(0.5)
        settled = round(time.monotonic() - t0, 1)
        time.sleep(1)
        phases = each(lambda m: vxj("machine", "get", m["id"])[0]["phase"], ms)
        alive = []
        for m in ms[1:]:
            try:
                alive.append(node_state(m["id"])["frozen"] is False)
            except (VxError, ValueError):
                alive.append(False)
        print(json.dumps({"stop_at_ms": delay, "ask": "taken", "points": seen,
                          "all_or_nothing": len(set(seen)) == 1 and "waiting" not in seen, "settled_s": settled,
                          "why": sorted({p.get("failed") for p in pts if p.get("failed")}),
                          "others": phases[1:], "others_answering": all(alive)}), flush=True)


def status(_):
    for m in load()["members"]:
        print(json.dumps(node_state(m["id"])))


def teardown(_):
    # by name, not from the state file: a run that died half way leaves things the file does not list
    os.execvp("bash", ["bash", os.path.join(HERE, "purge.sh")])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("setup"); p.add_argument("--n", type=int, default=3); p.add_argument("--rate", type=float, default=2000)
    p.add_argument("--tries", type=int, default=3); p.set_defaults(f=setup)
    p = sub.add_parser("run"); p.add_argument("--mode", required=True); p.add_argument("--trials", type=int, default=5)
    p.add_argument("--keep", action="store_true"); p.add_argument("--out"); p.set_defaults(f=run)
    p = sub.add_parser("abandon"); p.add_argument("--after", choices=["pause", "capture"], default="capture")
    p.add_argument("--watch", type=float, default=30); p.set_defaults(f=abandon)
    p = sub.add_parser("broken"); p.add_argument("--watch", type=float, default=40)
    p.add_argument("--delays", type=int, nargs="+", default=[0, 15, 40, 80, 150, 300, -1]); p.set_defaults(f=broken)
    sub.add_parser("status").set_defaults(f=status)
    sub.add_parser("teardown").set_defaults(f=teardown)
    a = ap.parse_args()
    a.f(a)
