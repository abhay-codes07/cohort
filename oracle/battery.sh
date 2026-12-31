#!/bin/bash
# The whole measurement run behind the README's tables, on a one-node cluster that runs the fork at rules 16.
# Every row of every table is written to OUT_DIR as it is measured; oracle/verify.py works the verdicts out
# again from those files, and results/ in this repository is one such run.
#
# usage: battery.sh [OUT_DIR=~/battery]
#        PARTS="modes faults failures bigger" by default; name fewer to run fewer. Each part makes its own group.
#        SCALE=1 by default: the number of cuts in each row is multiplied by it (the README's run used SCALE=1).
set -uo pipefail
cd "$(dirname "$0")/.."
OUT=${1:-$HOME/battery}; mkdir -p "$OUT"
PARTS=${PARTS:-modes faults failures bigger}
SCALE=${SCALE:-1}
want() { case " $PARTS " in *" $1 "*) return 0 ;; esac; return 1; }
oracle() { python3 oracle/cut.py "$@"; }
say() { echo; echo "== $(date -u +%H:%M:%S) $*"; }
n() { echo $(( $1 * SCALE )); }
group() { oracle teardown >/dev/null 2>&1; oracle setup "$@" | tail -1 | cut -c1-80; }

if want modes; then
  say "three machines: every way to take the cut"
  rm -f "$OUT/n3.jsonl"; group --n 3
  for round in 1 2 3 4; do      # in rounds, so that no mode has the host's quiet hour to itself
    oracle run --mode together --trials "$(n 50)" --out "$OUT/n3.jsonl" | tail -1
    oracle run --mode parallel --trials "$(n 25)" --out "$OUT/n3.jsonl" | tail -1
    oracle run --mode pause-all --trials "$(n 15)" --out "$OUT/n3.jsonl" | tail -1
    oracle run --mode one-by-one --trials "$(n 10)" --out "$OUT/n3.jsonl" | tail -1
    for gap in 25 50 100 250 500; do
      oracle run --mode staggered --gap-ms $gap --trials "$(n 5)" --out "$OUT/n3.jsonl" | tail -1
    done
  done
  python3 oracle/summary.py "$OUT/n3.jsonl" | tee "$OUT/n3.txt"
fi

if want faults; then
  # Needs fork/faults.sh build to have been run. One machine of the group is paused a second late.
  say "a machine paused 1 s late, the second meeting as built: the others must wait for it"
  rm -f "$OUT/faults.jsonl"; group --n 3
  bash fork/faults.sh on 1000 | tail -1; sleep 5
  oracle run --mode together --fault "paused 1 s late" --trials "$(n 20)" --out "$OUT/faults.jsonl" | tail -1
  say "a machine paused 1 s late, and no second meeting: what the meeting is for"
  bash fork/faults.sh on 1000 no-held | tail -1; sleep 5
  oracle run --mode together --fault "paused 1 s late, no second meeting" --trials "$(n 20)" --out "$OUT/faults.jsonl" | tail -1
  say "inside a hold made 4 s long: the worker restarted, and a member force-stopped"
  bash fork/faults.sh on 4000 | tail -1; sleep 5
  oracle broken --how worker-restart --watch 100 --delays 1500 2000 2500 1500 2000 2500 | tee "$OUT/in-hold-worker-restart.txt" | cut -c1-260
  oracle broken --delays 1500 2000 2500 1500 2000 2500 | tee "$OUT/in-hold-member-stop.txt" | cut -c1-260
  bash fork/faults.sh off | tail -1; sleep 5
  python3 oracle/summary.py "$OUT/faults.jsonl" | tee "$OUT/faults.txt"
fi

if want failures; then
  rm -f "$OUT/after-restart.jsonl"; group --n 3
  say "a member force-stopped around the ask"
  for round in 1 2 3; do oracle broken; done | tee "$OUT/member-stop.txt" | cut -c1-260
  say "after that member was started again: is the cut still judged, and consistent?"
  M=$(jq -r '.members[0].id' ~/.cohort-state.json)
  vx machine stop "$M" --force --wait >/dev/null 2>&1; vx machine start "$M" --wait >/dev/null 2>&1; sleep 20
  oracle run --mode together --trials 5 --out "$OUT/after-restart.jsonl" | tail -1
  say "the worker restarted in the middle: captures together"
  oracle broken --how worker-restart --watch 100 --delays 100 200 300 400 500 600 300 400 500 400 450 350 \
    | tee "$OUT/worker-restart-together.txt" | cut -c1-260
  say "the worker restarted in the middle: the same machines captured each alone (control)"
  oracle broken --how worker-restart --alone --watch 100 --delays 100 200 300 400 500 600 300 400 500 400 450 350 \
    | tee "$OUT/worker-restart-alone.txt" | cut -c1-260
  say "pause-all whose caller dies after the captures are asked"
  oracle abandon --after capture --watch 20 | tee "$OUT/abandon.txt" | cut -c1-200
  for m in $(jq -r '.members[].id' ~/.cohort-state.json); do vx machine resume "$m" --wait >/dev/null 2>&1; done
fi

if want bigger; then
  # A larger group. N machines and the two started from points to check them must fit the worker: the laptop
  # rig carries four at a quarter of the traffic; six stopped answering.
  N=${BIGGER:-4}
  say "$N machines"
  rm -f "$OUT/bigger.jsonl"; group --n "$N" --rate 500 --tries 4
  for round in 1 2; do
    for mode in together pause-all parallel one-by-one; do
      oracle run --mode $mode --trials "$(n 10)" --out "$OUT/bigger.jsonl" | tail -1
    done
  done
  python3 oracle/summary.py "$OUT/bigger.jsonl" | tee "$OUT/bigger.txt"
fi

oracle teardown | tail -1
sudo -n journalctl -u virtax-worker --since "-12 hours" --no-pager -o cat 2>/dev/null \
  | sed 's/\x1b\[[0-9;]*m//g' | grep -c "it is ordered again after a pause" | sed 's/^/keep orders given again, by the worker log: /' | tee "$OUT/keep-again.txt"
say "done"
