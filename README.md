# cohort: one owner for a point of several virtax machines

**In plain words.** Take a group photo one person at a time and you get a picture of a moment that never
happened: Alice still holds the ball, and Bob has already caught it. Saving servers one by one does the same
thing to a system. cohort teaches virtax to take the whole group's snapshot at one instant, as one command that
works completely or not at all, and it comes with a checker that proves the snapshot is right.

[![Watch the 2:38 video](docs/poster.jpg)](https://abhay-codes07.github.io/cohort/)

**Video (2:38):** [watch it here](https://abhay-codes07.github.io/cohort/), or open [docs/cohort-demo.mp4](docs/cohort-demo.mp4).

virtax takes a point of one machine. A system is several machines, and a point of each, taken one after the
other, is a state the system was never in. A caller can get a consistent cut today by pausing every machine,
capturing each, and resuming them, but then **the caller owns the pause**: if it dies in the middle, the
machines stay paused, and if one capture fails, the others are made anyway.

This entry moves that ownership into virtax. It is two things:

1. **A change to virtax itself** (a fork of 0.1.27): one new cluster change, `CaptureTogether`. Every point of
   the group is made in one change or none is, becomes ready in one change or fails in one change, and the
   worker, not the caller, holds the machines still, for a bounded time.
2. **An oracle** (this repository) that takes a cut, starts the points again, and decides from the points alone
   whether the cut is consistent. It runs unchanged on stock virtax and on the fork. Every number below comes
   from it, and `oracle/verify.py` works every verdict out again from the raw counters in `results/`.

The fork: **https://github.com/abhay-codes07/virtax**, branch `capture-together`. Its `CAPTURE-TOGETHER.md` says what changed, file by file.

```console
$ vx machine capture-together mch_efc7b677bfbf2de5b25f mch_e2ea4acf93a8df102ad9 mch_8b3462725157ee5485c6 --name before-migration
$ vx point get pnt_3906a1b416014add30dc
           ID: pnt_3906a1b416014add30dc
         Name: before-migration
      Machine: mch_efc7b677bfbf2de5b25f
        Ready: yes
Captured with: pnt_0ad10823ef5e14d20ccd, pnt_5afca0bfee9a87ae222b
```

The worker's log for that capture, one line per machine (microseconds since the epoch):

```
paused_us=90266  stilled_at=1798674886285789 frozen_at=1798674886337705 resumed_at=1798674886376059
paused_us=94135  stilled_at=1798674886286042 frozen_at=1798674886340641 resumed_at=1798674886380181
paused_us=108509 stilled_at=1798674886285635 frozen_at=1798674886327411 resumed_at=1798674886394145
```

The last machine was paused at ...286042; the first ran again at ...376059. All three were paused at once for
90 ms. That ordering, every resume after every pause, is the whole argument, and it is checked on every cut.

## What was measured, in one table

One laptop, nested virtualization (details and limits below). Three machines unless said.

| | one-by-one captures (stock) | single captures sent at once (stock) | pause all, capture, resume all (stock, from outside) | `capture-together` (the fork) |
|---|---|---|---|---|
| Cuts consistent, by the oracle | 0 of 40 | 100 of 100 | 60 of 60 | 200 of 200 |
| Cuts where every machine was paused at once, by the worker's log | 0 of 40 | 95 of 100 | by construction | 200 of 200 |
| One machine is slow to pause (1 s, injected) | - | nothing waits for it | the caller waits | the others stay paused until it is frozen: 40 of 40 consistent |
| Who holds the machines still | nobody | nobody | the caller | the worker |
| The holder dies | - | - | 3 of 3 machines still paused 20 s later, until someone resumes them | worker restarted mid-hold, 6 runs: machines answering again in 6 to 18 s, points all ready or all failed |
| One member cannot be captured | others are made | others are made | others are made; the caller cleans up | no point is made (refused), or all fail in one change: 27 of 27 runs all-or-nothing |
| How long a machine is paused (min / median / max) | 13 / 48 / 404 ms | 13 / 60 / 1,318 ms | 680 / 1,202 / 1,852 ms (as the caller sees it) | 13 / 50 / 222 ms |

Read it with these three things in mind:

- **The fork does not make a cut more consistent than a careful caller can.** Pause-all is also consistent
  every time. What the fork adds is that nobody outside has to be careful, or alive.
- **Captures sent at once also passed the oracle 100 of 100 here**, and the oracle alone cannot tell them from
  the fork. The worker's log can: in 5 of those 100 cuts a machine ran again 6 to 35 ms before another was
  paused. The oracle did not catch those five, which is its resolution on this host (about 450 frames a second
  on each stream). The fault-injection run below is the evidence that the mechanism, not luck, makes the cut.
- **The application's stall is not shorter.** The workload's longest silence had a median of 600 to 900 ms in
  every mode. On this host a machine's memory is slow at first touch after any capture, and that outweighs
  the pause.

## What "consistent" means here

For every ordered pair of machines (i, j), the point of j has received no more frames from i than the point of
i had decided to send. No frame is received before it was sent: no orphans. This is the no-orphan half of the
consistent-cut condition of Chandy and Lamport, checked on frames the application had consumed.

It is **crash-consistent, with memory**: each machine's point is its memory and disks at its own pause, as any
virtax point is, and the pauses overlap. It is not more than that:

- Frames in flight at the cut (sent, not yet received; a median of 6 here) are in no point, unless they are
  still in the sender's guest memory. Starting the group is like a network that dropped them: TCP connections
  do not survive, and the application reconnects and resends, as after a partition.
- No guest is asked to quiesce beyond virtax's existing before-capture hook. The outside world is not rolled
  back. Guest clocks stop at each member's own pause.

**Why the cut has no orphans.** Let `stilled_i` be when machine i was paused and `resumed_i` when it ran again.
The worker resumes no machine of the group before the *held* meeting, and a machine comes to that meeting only
paused and frozen. So `max(stilled) < min(resumed)`: there is an instant T when every machine is paused. A
frame that j's point has received was received before `stilled_j <= T`, so it was sent before T, while i was
running or before, so before `stilled_i`: i's point counts it as sent. The oracle checks the conclusion; the
worker's log checks the premise.

## How the oracle decides

Each machine runs `workload/chatter.py`: one TCP stream to every other machine, numbered frames, and two
counters per peer kept in memory only, `sent[p]` (incremented before the write) and `recv[p]` (after the read).
The oracle takes the cut, starts a machine from every point on a separate network, and reads the counters. The
workload stops traffic for good when it sees it runs from a point (`/sys/kernel/virtax/restored`), so the
counters read are those at the cut. Nothing is read from the live machines to decide.

What keeps it from passing by mistake:

- A group of fewer than two, a member whose workload does not run, or a point that does not start is an error,
  never a pass.
- A member that was stopped and started again counts from zero. Each stream opens with both ends telling their
  *life* (a random number made at process start), and counters are compared only when both points agree on both
  lives; otherwise the cut is "not judged". Without this the oracle called a consistent cut inconsistent by
  hundreds of thousands of frames (seen in development, not in the stored runs).
- One-by-one is the control that must fail, and it fails 60 of 60 times (113 to 965 orphan frames).
- `oracle/verify.py` recomputes every verdict and every overlap from the stored counters and timelines, and
  fails if one differs, or if a `capture-together` cut is inconsistent or was not all paused at once. It runs in
  CI. Last run: 656 cuts, 0 differences.

## Results

One laptop (16 GB): the fork of virtax 0.1.27, one node at rules 16, in a QEMU VM inside WSL2 on Windows, so
virtax's machines run three levels deep. Machines of 256 MiB. Every time here is slower and noisier than on a
server. The workload is paced for 2,000 frames a second on each stream and achieved about 450 (three machines)
and 240 (four). `oracle/battery.sh` is the whole run; its raw output is `results/`.

### The cut

| Three machines | Cuts | Consistent | Orphan frames in an inconsistent cut | All paused at once for (min / median / max) | A machine ran again before another was paused |
|---|---|---|---|---|---|
| one-by-one | 40 | 0 | 113 to 574 | never | 40 of 40 |
| captures sent 500 ms apart | 20 | 3 | 4 to 120 | never | 20 of 20 |
| 250 ms apart | 20 | 14 | 1 to 30 | never | 20 of 20 |
| 100 ms apart | 20 | 16 | 1 to 113 | never | 20 of 20 |
| 50 ms apart | 20 | 18 | 1 to 2 | at most 4 ms | 19 of 20 |
| 25 ms apart | 20 | 18 | 1 to 4 | at most 30 ms | 12 of 20 |
| sent at once | 100 | 100 | - | -34 / 28 / 76 ms | 5 of 100 |
| pause-all | 60 | 60 | - | (held by the caller) | - |
| `capture-together` | 200 | 200 | - | 13 / 40 / 165 ms | 0 of 200 |

Of the 91 staggered cuts where a machine ran again before another was paused, the oracle caught 31. A cut can
be taken wrongly and still hold no orphan, when no frame happened to cross in the gap; so the oracle proves a
cut bad, and the timeline is needed to say why a cut is good.

Four machines, 20 cuts each: one-by-one 0 of 20 (499 to 965 orphan frames); pause-all 20 of 20, group held
1,099 / 1,395 / 2,195 ms as the caller sees it; sent at once 20 of 20; `capture-together` 20 of 20, all paused
at once for 21 / 51 / 93 ms, a machine paused for 22 / 76 / 853 ms.

### The control that shows what the second meeting is for

A worker built with the `together-faults` feature pauses one machine of every group one second late. With the
fork as built, the others wait for it. With the second meeting also switched off, they do not.

![When each machine was paused, with and without the second meeting](docs/timeline.svg)

| One machine paused 1 s late | Cuts | Consistent | The other machines were paused for (median) | All paused at once |
|---|---|---|---|---|
| the fork as built | 40 | 40 | 1,046 ms | 40 of 40 (20 / 34 / 77 ms) |
| no second meeting | 31 | 19 | 40 ms | 0 of 31: the first ran again 939 to 1,163 ms before the last was paused |

Twelve of the 31 cuts without the meeting held 1 to 17 orphan frames. The other 19 were taken just as wrongly
and no frame happened to cross. Two runs (`results/faults-1.jsonl`, `faults-2.jsonl`; the second ended after
11 cuts without the meeting, on an error).

The price is plain in the same table: a slow member makes every member wait. The wait is bounded: a machine is
paused for its own freeze, plus at most 10 s for the slowest member of its group, and then every machine runs
again and the group fails.

### Failures

`oracle/cut.py broken` asks for a group capture of three machines and breaks something at a chosen moment.
"All or nothing" means: afterwards the three points are all ready or all failed. Groups that became ready were
started again and judged.

| What was broken | Runs | Refused whole | All failed | All ready | Ready groups judged consistent | Some ready, some not | Machines afterwards |
|---|---|---|---|---|---|---|---|
| a member force-stopped, from before the ask to 300 ms after | 21 | 4 | 8 | 9 | 9 of 9 | 0 | the other two answering within 4.1 s |
| the worker restarted 100 to 600 ms after the ask | 12 | 0 | 4 | 8 | 8 of 8 | 0 | all three answering within 6.2 s |
| the worker restarted inside a hold made 4 s long | 6 | 0 | 2 | 4 | 4 of 4 | 0 | all three answering within 6.2 to 17.6 s |
| a member force-stopped inside that hold | 6 | 0 | 2 | 4 | 3 of 4 (one not judged) | 0 | the other two answering within 4.2 s |
| control: the same worker restart, three single captures | 12 | 0 | 0 | 12 | (not a group) | 0 | all answering |
| control: a pause-all caller that dies after asking | 1 | - | - | - | - | - | 3 of 3 still paused after 20 s |

- A paused machine does not stay paused when the worker dies: the restarted worker resumes it. That is the
  difference from the last row, where nothing owns the pause. This is how virtax means pause to work, not a
  bug; it is why the hold belongs in the worker.
- A group fails all at once with "a point captured together with it failed or was removed before they were
  ready". A group that fails after a worker restart takes about 41 s to settle (the restarted worker's 30 s
  wait for the group, then the cluster's change).
- The one group not judged: a started point's workload did not notice it was restored (its senders were blocked
  in a write since before the cut). The workload now looks when asked for its counters too; that run was not
  taken again.
- An earlier run of this part is in `results/earlier/`. Its ready groups were not judged, because the rig's
  stopped member came back without its workload (the rig had not synced its files to disk before the forced
  stop). The rig was fixed and the part run again; the earlier all-or-nothing counts agree (45 of 45).
- Five cuts taken after the stopped member was started again: 5 of 5 consistent (`results/after-restart.jsonl`).

### Seen on the way, not yet shown on stock virtax

- **An order to keep a point's state can fail after a worker restart** ("the pool has no free segment"), and
  nothing gave it again; the point stayed neither ready nor failed. The fork gives the order again (three
  times, 2, 4 and 8 s apart) and, for a group, tells the cluster when that is not enough. Over the last run the
  worker's log shows 83 orders given again. It is not a full cure for single captures: in the earlier run 3 of
  12 control runs still left a point waiting after 100 s (`results/earlier/worker-restart-alone.txt`); in the
  last run, 0 of 12. All of this was seen on the fork's build. We have not reproduced it on a stock binary, so
  it is an observation, not a bug report.
- A work waiting to meet its group now also watches the cluster's state, and ends its wait at once when a point
  of the group has failed. Before that, the other members waited out their 30 s for a group the cluster had
  already failed (one development run took 23 s to settle; runs now settle in 0.6 s when the stop comes first).

## How it works

Cluster (`cluster/src/apply/together.rs`, rules 16):

- `CaptureTogether { captures }` applies each capture as a single capture is applied. If one is refused, the
  state is put back as it was and the refusal is the change's.
- Refused for fewer than two machines, a machine named twice, a hibernated machine, and machines that different
  workers run.
- Each point lists its group in `Point.together`. A point of a group is made ready only in the change in which
  every point of the group can be. A point that failed, or was removed before the group was ready, fails the
  others in the same change; so does the worker's word that it could not take them as one (`Reported::Apart`).
- Below rules 16 the control refuses the request before anything is proposed, because a node of an older build
  stops when it is sent a kind of change it does not know.

Worker (`worker/bin/src/work/together.rs`, `work.rs`):

- The work for each machine meets the others twice. *Ready*, before it pauses its machine (30 s at most): no
  machine is paused for one that is not ready. *Held*, once its machine is paused and its memory and disks are
  frozen, before it resumes it (10 s at most): no machine runs on before the last is frozen.
- A meeting ends one way for everyone at it: all came, or one waited too long, or the cluster no longer has the
  group. Then none goes on, every machine is resumed, and the cluster is told, so the points fail together.
- The guest's before-capture hook runs before the first meeting, so a slow hook costs the others no pause.

Tests in the fork:

| What | Count |
|---|---|
| The change: all-or-nothing, ready together, fail together, the worker's word, refusal below rules 16 | 13 |
| The fork against stock 0.1.27, change by change, on two logs of about 3,800 changes at rules 15, then the raise to 16 | 3 |
| The worker's meeting: nobody goes on before all came, one outcome for all, the bounded wait, a work dropped mid-wait, a wait ended by the cluster, a work that comes after the meeting ended | 7 |
| Mutants: the new code broken on purpose, one promise at a time (`fork/mutants.py`, run on a GitHub runner, `fork/mutants-results.jsonl`) | 18 made, 16 caught by the tests. One of them found a gap in the worker's tests, closed by a seventh test. The two not caught, `ready-alone-2` and `apart-of-a-ready-point`, each remove a second guard that no test reaches |
| virtax's own cluster suite on the fork | upstream's: 1,275 of 1,276 library tests passed on the full run; the one that failed, a limit on reads when points settle, was fixed and passes |

The second row is what makes the fork safe to roll out node by node: below the raise it leaves, after every
change, the state stock 0.1.27 leaves, and the raise changes nothing but the rules number. Rules 16 here is the
fork's own; upstream will give that number to something else, so a cluster of this fork must not be upgraded
to an upstream build.

## Run it

Needs a virtax cluster that runs the fork at rules 16, `vx` set up (`VIRTAX_API`, `VIRTAX_API_KEY`), `python3`
and `jq`. The one-by-one, parallel, staggered and pause-all modes also run on stock virtax.

```sh
python3 -m unittest discover -s oracle                     # the oracle's own tests; no cluster needed
python3 oracle/verify.py                                   # every verdict in results/, worked out again; no cluster needed

fork/build.sh && fork/deploy.sh                            # build the fork and put it on a one-node cluster
python3 oracle/cut.py setup --n 3
python3 oracle/cut.py run --mode one-by-one --trials 3     # the control: must be inconsistent
python3 oracle/cut.py run --mode together --trials 3
python3 oracle/cut.py broken                               # a member force-stopped around the ask
python3 oracle/cut.py broken --how worker-restart          # the worker restarted in the middle
fork/faults.sh build && fork/faults.sh on 1000 no-held     # one machine paused 1 s late, no second meeting
python3 oracle/cut.py teardown                             # removes only what is named cohort-*
bash oracle/battery.sh                                     # everything in this README
```

## Where to look

| Question | Where |
|---|---|
| What does it do with virtax? | The fork's `CAPTURE-TOGETHER.md`; `cluster/src/apply/together.rs`; `worker/bin/src/work/together.rs` |
| How hard was it? | A new kind of change at a new rules number, with replay against stock: `cluster/tests/sixteenth_replay.rs`. The two-meeting protocol and its failure paths: `work.rs`, `held_still` |
| How well is it built? | `cluster/src/apply/point_tests/together_tests.rs` (13), the worker's seven tests, `fork/mutants.py`, `oracle/test_check.py`, `oracle/verify.py`, CI in both repositories |
| Is a number in this README real? | `results/*.jsonl` hold the raw counters and timelines of every cut; `python3 oracle/verify.py` recomputes them |
| What is new, and when was it made? | All of it, during the hackathon. Group snapshots are old (VMware and Hyper-V have them; Chandy and Lamport, 1985). Other entries take consistent cuts of virtax machines from outside, with pause-all. New here: the group capture as one change inside virtax's own log and worker, with a hold the worker owns, and the measurements of what that buys and what it does not |

## Limits

- **One worker.** A group whose machines different workers run is refused. Across workers the *held* meeting
  would have to be agreed through the cluster; that is not built.
- **Any failure of a member fails the group.** The caller asks again. There is no partial retry.
- **One slow host, one node.** Nothing here was measured on bare metal, on more than one node, or with groups
  larger than four (six did not fit this host's memory together with the machines started to check them).
- **The oracle is coarse here.** At about 450 frames a second it missed five cuts that the timeline shows were
  taken wrongly by up to 35 ms. The claim for the fork rests on the timeline and the fault-injection run as
  much as on the counters.
- **A pause can be long.** The median is 50 ms, but a member waits for the slowest of its group, up to 10 s.
- **The workload is synthetic.** It shows no orphan frames; it is not a database. A cut without orphans is what
  a database's own crash recovery needs to be correct, and no more.
- **Starting the group again is not part of this.** Each point starts as any point does, with a new address;
  the oracle puts the started points on a separate network only to read them.

## Licence

`oracle/`, `workload/` and the scripts in `fork/` are this project's own, under the MIT licence. The fork is
virtax, under virtax's licences.
