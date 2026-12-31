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
  staggered    send the captures --gap-ms apart without waiting for one another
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


def few_at_once(fn, items, at_once=2):
    """As each, with at most `at_once` under way: for work that takes the worker's memory."""
    out = []
    for i in range(0, len(items), at_once):
        out += each(fn, items[i:i + at_once])
    return out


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
        # synced: a member force-stopped in the failure tests must find both files when it starts again
        exec_in(m["id"], "sh", "-c", "cat > /run.tmp && mv /run.tmp /run.sh && sync", input=run)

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


def take(s, mode, label, gap_ms=0):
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
    elif mode == "staggered":
        # captures sent without waiting for one another, `gap` apart: what a caller's own latency does
        def later(k_m):
            time.sleep(k_m[0] * gap_ms / 1000)
            return capture(k_m[1], label)
        pts = each(later, list(enumerate(ms)))
    elif mode == "pause-all":
        each(lambda m: vx("machine", "pause", m["id"], "--wait"), ms)
        t["paused_s"] = time.monotonic() - t0
        pts = each(lambda m: capture(m, label), ms)
        t["captured_s"] = time.monotonic() - t0
        each(lambda p: vx("point", "wait", p["point"]), pts)
        t["ready_s"] = time.monotonic() - t0
        each(lambda m: vx("machine", "resume", m["id"], "--wait"), ms)
        # what the caller can see of the hold: from the first pause sent to the last resume answered
        t["held_api_s"] = time.monotonic() - t0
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


def paused_ms(points):
    """How long the worker had each machine paused for its point, from the worker's own log (the fork
    logs it for every capture of a running machine). Empty where the log has no such line: stock
    virtax, or a machine that was paused already when it was captured."""
    try:
        import subprocess
        log = subprocess.run(["sudo", "-n", "journalctl", "-u", "virtax-worker", "--since", "-10 min",
                              "--no-pager", "-o", "cat"], capture_output=True, timeout=60).stdout.decode()
    except Exception:
        return {}
    import re
    found = {}
    for line in re.sub(r"\x1b\[[0-9;]*m", "", log).splitlines():
        if "runs again" not in line or "paused_us=" not in line:
            continue
        line = line.split("runs again", 1)[1]
        fields = dict(f.split("=", 1) for f in line.split() if "=" in f)
        if fields.get("point") in points:
            found[fields["point"]] = {"paused_ms": round(int(fields["paused_us"]) / 1000, 1),
                                      **{x: int(fields[x]) for x in ("stilled_at", "frozen_at", "resumed_at")
                                         if x in fields}}
    return found


def overlap_ms(timeline):
    """For how long every machine of the cut was paused at once, from the worker's log of when it paused
    and resumed each: the first resume minus the last pause. Negative: a machine ran again before another
    was paused, and what it sent then can be an orphan in the other's point. None without the log."""
    if not timeline or any("stilled_at" not in t or "resumed_at" not in t for t in timeline.values()):
        return None
    return round((min(t["resumed_at"] for t in timeline.values())
                  - max(t["stilled_at"] for t in timeline.values())) / 1000, 1)


def rate_fps(members, over=1.0):
    """Frames a second each stream really carries now, by the senders' own clocks."""
    one = each(lambda m: node_state(m["id"]), members)
    time.sleep(over)
    two = each(lambda m: node_state(m["id"]), members)
    rates = [(b["sent"][p] - a["sent"][p]) * 1e9 / (b["now_ns"] - a["now_ns"])
             for a, b in zip(one, two) for p in a["sent"] if b["now_ns"] > a["now_ns"]]
    return {"min": round(min(rates)), "median": round(sorted(rates)[len(rates) // 2])} if rates else {}


# ---- checking a cut from its points alone ------------------------------------
def revive(s, p, label):
    """Starts a machine from the point on the separate network, reads the workload's counters as the
    point has them, and removes the machine. None when the point does not start or does not answer."""
    try:
        disk = vxj("disk", "copy", p["disk"], "--name", label)[0]["id"]
        vx("disk", "wait", disk)
        m = vxj("machine", "create", disk, "--point", p["point"], "--name", label,
                "--net", f"eth0={s['vnet']}", "--wait")[0]
    except VxError as e:
        print(f"a point did not start: {str(e)[-200:].strip()}", file=sys.stderr)
        return None
    st, why, t0 = None, "", time.monotonic()
    while time.monotonic() - t0 < 15:
        try:
            st = node_state(m["id"])
            if st["frozen"]:
                break
            why = f"its workload does not see it was restored (restored={st.get('restored')}, born={st.get('born')})"
        except (VxError, ValueError) as e:
            why = str(e)[-160:].strip()
        time.sleep(0.2)
    if st is None or not st["frozen"]:
        print(f"a point's machine did not answer as restored within 15 s: {why}", file=sys.stderr)
    vx("machine", "stop", m["id"], "--force", "--wait", check=False)
    vx("machine", "remove", m["id"], "--disks", "boot", check=False)
    return st


def check(states):
    """states: member name -> counters read from that member's point.
    Returns (orphans, unsure): the orphan frames per pair, and the pairs that cannot be judged because
    the two points do not count the same lives of each other (a member was started again and the
    streams had not opened again by the cut)."""
    bad, unsure = {}, []
    for j, sj in states.items():
        for i, got in sj["recv"].items():
            si = states[i]
            if "life" in si and (sj["from_life"][i] != si["life"] or si["to_life"][j] != sj["life"]):
                unsure.append(f"{i}->{j}")
                continue
            sent = si["sent"][j]
            if got > sent:
                bad[f"{i}->{j}"] = got - sent
    return bad, unsure


def run(a):
    s = load()
    if len(s["members"]) < 2:
        sys.exit("no group to cut: setup has not finished with at least two members")
    results = []
    for k in range(a.trials):
        label = f"{s['tag']}-{a.mode}-{k}"
        try:
            rate = rate_fps(s["members"])
            each(lambda m: node_state(m["id"], "/stall-reset"), s["members"])
            before = {m["name"]: node_state(m["id"]) for m in s["members"]}
        except (VxError, ValueError, KeyError) as e:
            # a member that does not answer is a broken group, not a cut to judge
            r = {"trial": k, "mode": a.mode, "error": f"a member does not answer before the cut: {str(e)[-120:].strip()}"}
            print(json.dumps(r), flush=True)
            results.append(r)
            break
        pts, timing = take(s, a.mode, label, a.gap_ms)
        s["points"] += [p["point"] for p in pts]
        save(s)
        time.sleep(0.3)
        try:
            after = {m["name"]: node_state(m["id"]) for m in s["members"]}
        except (VxError, ValueError):
            after = before
        worker_says = paused_ms({p["point"] for p in pts})
        # a machine from each point needs as much memory as a member: all at once only for a small group
        got = (each if len(pts) <= 3 else few_at_once)(lambda p: revive(s, p, f"{label}-{p['member']}"), pts)
        states = {p["member"]: g for p, g in zip(pts, got)}
        if any(g is None or not g["frozen"] for g in got):
            r = {"trial": k, "mode": a.mode, "error": "a point did not start, or did not see it was restored"}
        else:
            orphans, unsure = check(states)
            r = {"trial": k, "mode": a.mode,
                 "error": f"not judged: {unsure} count different lives of each other"} if unsure else {}
        timeline = {p["member"]: {x: v for x, v in worker_says[p["point"]].items() if x != "paused_ms"}
                    for p in pts if p["point"] in worker_says}
        if "error" not in r:
            r = {
                "trial": k, "mode": a.mode, **({"gap_ms": a.gap_ms} if a.mode == "staggered" else {}),
                **({"fault": a.fault} if a.fault else {}),
                "consistent": not orphans, "orphans": orphans,
                "orphan_frames": sum(orphans.values()),
                # frames sent and not yet read at the cut: a cut with none in flight would prove little
                "in_flight": sum(max(0, states[i]["sent"][j] - states[j]["recv"][i])
                                 for i in states for j in states[i]["sent"]),
                # the counters as read from the points, so that the verdict can be worked out again
                "counters": {n: {x: g[x] for x in ("sent", "recv", "life", "to_life", "from_life") if x in g}
                             for n, g in states.items()},
                "timing": {x: round(v, 3) for x, v in timing.items()},
                "stall_ms": {n: round(after[n]["max_stall_ms"], 1) for n in after},
                "paused_ms": {p["member"]: worker_says[p["point"]]["paused_ms"] for p in pts
                              if p["point"] in worker_says},
                # when the worker paused, froze and resumed each machine (microseconds since the epoch)
                "timeline": timeline, "overlap_ms": overlap_ms(timeline),
                # frames a second each stream carried just before the cut: what skew the cut can show
                "rate_fps": rate,
                "live_resets": sum(sum(after[n]["resets"].values()) - sum(before[n]["resets"].values()) for n in after),
                "live_gaps": sum(sum(after[n]["gaps"].values()) - sum(before[n]["gaps"].values()) for n in after),
            }
        print(json.dumps(r), flush=True)
        results.append(r)
        if a.out:
            with open(a.out, "a") as f:
                f.write(json.dumps(r) + "\n")
        if not a.keep:
            each(lambda p: vx("point", "remove", p["point"], check=False), pts)
    ok = sum(1 for r in results if r.get("consistent"))
    print(json.dumps({"mode": a.mode, "trials": len(results), "consistent": ok,
                      "inconsistent": sum(1 for r in results if r.get("consistent") is False),
                      "errors": sum(1 for r in results if "error" in r)}))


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


def whole_again(members, within=60):
    """Waits until a group one of whose members was started again is whole: every stream open again, each
    end counting the other's present life. A cut taken before that cannot be judged."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < within:
        try:
            st = {m["name"]: node_state(m["id"]) for m in members}
            if all(st[j]["from_life"][i] == st[i]["life"] and st[i]["to_life"][j] == st[j]["life"]
                   for i in st for j in st if i != j):
                time.sleep(1)
                return True
        except (VxError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    return False


def broken(a):
    """A capture-together while one of its machines is force-stopped, the stop sent at several moments
    around the ask: is the outcome all or nothing every time, and is any machine left held?"""
    import threading
    s = load()
    ms = s["members"]
    restart = a.how == "worker-restart"
    for delay in a.delays:
        first = vxj("machine", "get", ms[0]["id"])[0]
        if (first["phase"], first["wanted"]) != ("running", "running"):
            vx("machine", "stop", ms[0]["id"], "--force", "--wait", check=False)
            vx("machine", "start", ms[0]["id"], "--wait")
            whole_again(ms)
        import subprocess
        blow = (lambda: subprocess.run(["sudo", "-n", "systemctl", "restart", "virtax-worker"], capture_output=True)) \
            if restart else (lambda: vx("machine", "stop", ms[0]["id"], "--force", check=False))
        killer = threading.Timer(max(delay, 0) / 1000, blow)
        if delay < 0 and restart:
            continue
        if delay < 0:
            vx("machine", "stop", ms[0]["id"], "--force", check=False)
        else:
            killer.start()
        t0 = time.monotonic()
        try:
            if a.alone:
                # the control: the same machines captured each alone, at once, as stock virtax does it
                got = each(lambda m: vxj("machine", "capture", m["id"], "--name", f"{s['tag']}-broken")[0], ms)
            else:
                got, _ = vxj("machine", "capture-together", *[m["id"] for m in ms], "--name", f"{s['tag']}-broken")
        except VxError as e:
            killer.cancel()
            pts = vxj("point", "list")[0]["points"]
            made = [p for p in pts if p.get("name") == f"{s['tag']}-broken" and p["id"] not in s["points"]]
            print(json.dumps({"how": a.how, "stop_at_ms": delay, "ask": "refused", "why": str(e)[-160:].strip(),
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
        # every machine that should run answers, and its workload moves frames: asked for up to 20 s, since
        # a worker that has just started again may not carry an exec at once
        those, alive, t1 = (ms if restart else ms[1:]), [], time.monotonic()
        while time.monotonic() - t1 < 20:
            alive = []
            for m in those:
                try:
                    one = node_state(m["id"])
                    time.sleep(0.3)
                    two = node_state(m["id"])
                    alive.append(one["frozen"] is False and sum(two["sent"].values()) > sum(one["sent"].values()))
                except (VxError, ValueError):
                    alive.append(False)
            if all(alive):
                break
            time.sleep(1)
        answered = round(time.monotonic() - t1, 1)
        if restart:
            phases = [None] + phases
        # a group whose points all became ready is a cut like any other: it is judged from its points
        judged = None
        if seen and set(seen) == {"ready"} and not a.alone:
            by = {p["of"]: p for p in pts}
            cut = [{"member": m["name"], "point": by[m["id"]]["id"], "disk": by[m["id"]]["disks"][0]["disk"]}
                   for m in ms]
            got2 = each(lambda p: revive(s, p, f"{s['tag']}-broken-{p['member']}"), cut)
            if any(g is None or not g["frozen"] for g in got2):
                judged = "a point did not start"
            else:
                orphans, unsure = check({p["member"]: g for p, g in zip(cut, got2)})
                judged = f"not judged: {unsure}" if unsure else ("consistent" if not orphans else orphans)
        if not a.keep:
            each(lambda i: vx("point", "remove", i, check=False), ids)
        print(json.dumps({"how": a.how, "alone": a.alone, "stop_at_ms": delay, "ask": "taken", "points": seen,
                          "cut": judged,
                          "all_or_nothing": len(set(seen)) == 1 and "waiting" not in seen, "settled_s": settled,
                          "why": sorted({p.get("failed") for p in pts if p.get("failed")}),
                          "others": phases[1:], "others_answering": all(alive), "answering_after_s": answered}), flush=True)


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
    p.add_argument("--keep", action="store_true"); p.add_argument("--out")
    p.add_argument("--gap-ms", type=int, default=100)
    p.add_argument("--fault", help="a name for the fault the worker was built and started with (see fork/faults.sh): "
                                   "written into each row, and such rows are not held to the group capture's promise")
    p.set_defaults(f=run)
    p = sub.add_parser("abandon"); p.add_argument("--after", choices=["pause", "capture"], default="capture")
    p.add_argument("--watch", type=float, default=30); p.set_defaults(f=abandon)
    p = sub.add_parser("broken"); p.add_argument("--watch", type=float, default=40)
    p.add_argument("--delays", type=int, nargs="+", default=[0, 15, 40, 80, 150, 300, -1])
    p.add_argument("--how", choices=["member-stop", "worker-restart"], default="member-stop")
    p.add_argument("--alone", action="store_true"); p.add_argument("--keep", action="store_true"); p.set_defaults(f=broken)
    sub.add_parser("status").set_defaults(f=status)
    sub.add_parser("teardown").set_defaults(f=teardown)
    a = ap.parse_args()
    a.f(a)
