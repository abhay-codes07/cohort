#!/bin/bash
# Run workload/memcheck.py in N fresh machines for SECS seconds, with nothing else done to them, and report.
# usage: memcheck.sh [N=8] [SECS=60] [MEMORY=256M]
set -uo pipefail
N=${1:-8}; SECS=${2:-60}; MEM=${3:-256M}
cd "$(dirname "$0")/.."
TAG=cohort-mem-$(date +%s | tail -c 6)
NET=$(vx network create --name "$TAG" --json | jq -r .id)
IMG=$(vx disk from-image docker.io/library/python:3.12-alpine --name "$TAG-img" --json | jq -r .id)
vx disk wait "$IMG" >/dev/null
ids=()
for i in $(seq 1 "$N"); do
  D=$(vx disk copy "$IMG" --name "$TAG-$i" --json | jq -r .id); vx disk wait "$D" >/dev/null
  ids+=("$(vx machine create "$D" --name "$TAG-$i" --cpus 1 --memory "$MEM" --net "eth0=$NET" --wait --json -- sh -c 'while [ ! -f /go ]; do sleep 0.2; done; python3 -u /memcheck.py >/mem.log 2>&1; echo "exit $?" >>/mem.log; exec sleep 100000' | jq -r .id)")
done
for m in "${ids[@]}"; do
  vx machine exec "$m" --input -- sh -c 'cat > /memcheck.py && touch /go' < workload/memcheck.py
done
sleep "$SECS"
for m in "${ids[@]}"; do
  echo "$m $(vx machine exec "$m" --timeout 10s -- sh -c 'tail -1 /mem.log; dmesg | grep -c segfault' 2>&1 | tr '\n' ' ' | cut -c1-200)"
done
uptime
