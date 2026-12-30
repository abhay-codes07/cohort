# cohort: capture several virtax machines at one instant

**Status: work in progress.** The fork builds, a single-node cluster runs it at rules 16, and
`vx machine capture-together` works end to end. Sections marked *not yet measured* have no result behind them.

virtax captures a point of one machine: its memory and disks at one instant. A system is usually more than one
machine. Capture a database and its replica one after the other and the two points disagree: the replica's point
holds writes the primary's point never made. Starting both points gives a state the system was never in.

This entry adds a group capture to virtax's core, and the test rig that shows what it changes.

- `fork/` builds the changed virtax: a fork of 0.1.27 with one new cluster change, `CaptureTogether`, at a new
  rules number (16). The fork itself is a separate repository (link to come).
- `oracle/` takes a cut of a group of machines and proves, from the points alone, whether the cut is consistent.
  It runs unchanged against stock virtax and against the fork.
- `workload/` is what runs inside the machines so that an inconsistent cut can be detected.

## For judges

1. What is new in virtax itself: `vx machine capture-together M1 M2 ...` asks for a point of each machine in one
   change that the cluster applies whole or not at all. The worker holds every machine still before it resumes
   any. The points become ready in one change, and if one can never become ready none does.
2. The evidence is the oracle's output: stock one-by-one captures are inconsistent every time; the group capture
   was consistent in 3 of 3 cuts (a small sample, on one laptop).
3. The honest caveat is in [What stock virtax already does](#what-stock-virtax-already-does): pausing every
   machine through the public API, capturing, and resuming also gives a consistent cut. What the core change
   adds is in that section too.
4. [Limits](#limits) lists what this does not do.

## How the oracle decides

Each machine of the group runs `workload/chatter.py`. It keeps one TCP stream to every other machine and sends
numbered frames on it. For each peer it keeps two counters, in memory only:

- `sent[p]`: frames it has decided to send to `p`, incremented before the write;
- `recv[p]`: frames it has fully read from `p`, incremented after the read.

In a consistent cut, for every ordered pair (i, j), the point of j has received no more frames from i than the
point of i had decided to send: `recv_j[i] <= sent_i[j]`. A frame cannot have been received before it was sent.
The difference, when positive, is the number of orphan frames.

The oracle takes the cut, then starts a machine from every point on a separate network and reads the counters.
The workload stops all traffic for good when it sees it runs from a point (`/sys/kernel/virtax/restored`), so the
counters read are those at the cut. Nothing is read from the live machines to decide.

A group with fewer than two members, or one whose workload is not running on every member, is an error, never a
pass.

## Results so far

Measured on one laptop: virtax 0.1.27, single node, inside a QEMU VM inside WSL2 (three levels of
virtualization, so every time below is far slower than on a real server). Three machines, 256 MiB each.

| How the cut is taken (stock virtax) | Trials | Consistent | Orphan frames per cut |
|---|---|---|---|
| one-by-one: capture, wait for the point, next | 3 | 0 | 44 to 122 |
| sequential: captures sent back to back, no wait | 4 | 4 | 0 |
| parallel: captures sent at once | 4 | 4 | 0 |
| pause-all: pause all, capture all, wait, resume all | 4 | 4 | 0 |
| `capture-together` (the fork, rules 16) | 3 | 3 | 0 |

The sequential and parallel rows pass by accident, not by design. On this slow host each capture holds its
machine still for 0.2 to 1.6 s, and the calls return in under 0.15 s, so every machine happened to be still
while the others were captured. Nothing in stock virtax makes that so: on a server where a capture holds a
machine for tens of milliseconds, or with more machines than fit in that window, the holds stop overlapping.
*Not yet measured*: the group size at which these rows start to fail.

### A member stopped in the middle

`oracle/cut.py broken` asks for a group capture of three machines and force-stops one of them at a chosen moment
around the ask. Seven runs, one per moment:

| Stop sent | What the cluster did | Points made | Points ready | Points failed | Other two machines |
|---|---|---|---|---|---|
| before the ask, and at 0 ms | refused the whole change | 0 | 0 | 0 | running |
| 15, 40 and 150 ms after | took it, then failed all three within 2.8 s | 3 | 0 | 3 | running, answering |
| 80 and 300 ms after | took it; all three ready within 3.6 s | 3 | 3 | 0 | running, answering |

In no run were some points ready and others not, and in no run was a machine left paused. The stopped machine's
point failed with virtax's own reason ("its machine stopped before the point's state was kept"); the other two
failed with "a point captured together with it failed or was removed before they were ready".

## What stock virtax already does

A caller can pause every machine, capture every machine, wait, and resume every machine. That cut is consistent
(the pause-all row). The core change does not make a cut more consistent than that. It changes three other
things:

- **All or nothing.** With pause-all, a capture that is refused half way leaves some points made and others not,
  and the caller must clean up. `CaptureTogether` is one change in the cluster's log: every capture is applied or
  none is, the points become ready together, and one that fails fails the rest.
- **No caller to die.** With pause-all, a caller that dies after pausing leaves the group paused until someone
  resumes it. With `CaptureTogether` the worker holds and resumes the machines itself, and a wait that is not met
  ends in a bounded time (10 s) with every machine resumed. Measured for pause-all with `oracle/cut.py abandon`:
  20 s after the caller stopped, 3 of 3 machines were still paused. *Not yet measured*: the same for a
  `capture-together` whose member never arrives.
- **Nobody is held for a machine that is not ready.** The worker's work for each machine first waits, machine
  untouched, until the work for every other machine is ready to hold its own; only then is any machine paused.
  In 9 member captures the wait at the *held* meeting, which is what the group adds to one machine's hold, was
  0.04 to 51 ms (worker log, `waited_us`). *Not yet measured*: the whole hold against pause-all.

## How it works

Cluster (`cluster/src/apply/together.rs`, rules 16):

- `CaptureTogether { captures }` applies each capture as a single capture is applied. If one is refused, the
  state is put back as it was and the refusal is the change's.
- It is refused for fewer than two machines, a machine named twice, a hibernated machine, and machines that
  different workers run.
- Each point lists the group in `Point.together`.
- A point of a group is made ready only in the change in which every point of the group could be made ready.
- A point of a group that failed, or was removed before the group was ready, fails the others in the same change.

Worker (`worker/bin/src/work/together.rs`):

- The work for each machine meets the others twice: *ready* (before it holds its machine still) and *held* (once
  its machine is paused and its memory and disks are frozen, before it resumes it).
- A meeting ends one way for everyone at it: all came, or one waited too long and none goes on.

Tests: ten for the cluster state machine, including every order in which the worker's reports for three points
can arrive; five for the worker's meeting, including the race between the last arrival and the first timeout.

## Run it

Needs a virtax cluster and `vx` set up (`VIRTAX_API`, `VIRTAX_API_KEY`), `python3` and `jq`.

```sh
python3 oracle/cut.py setup --n 3
python3 oracle/cut.py run --mode one-by-one --trials 3     # the failing control
python3 oracle/cut.py run --mode pause-all --trials 3
python3 oracle/cut.py teardown                             # removes only what is named cohort-*
```

## Limits

- One worker only. Machines that different workers run are refused. Across workers the *held* meeting has to be
  agreed through the cluster's log; that is not built.
- A group member whose capture fails after the group was released tries again alone and never meets the others;
  the group's points then stay unready until one is removed. The worker has no way yet to tell the cluster that
  a capture failed.
- No replay test against a rules-15 log, which upstream has for each new rules number.
- The SDK's `Point` does not show `together` yet; the control API's does.
- Starting the group again is not part of this: each point starts as any point does, with a new address.
- Every number here is from one laptop under three levels of virtualization. On that host about one new machine
  in eight came up damaged under load (a segfault in Python, or a process that never answers), cause unknown;
  the oracle rebuilds the group when a member is not healthy.

## Licence

`oracle/` and `workload/` are this project's own. The fork is virtax, under virtax's licences.
