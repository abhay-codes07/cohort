#!/bin/bash
# One-off: print the JSON shapes the oracle depends on. Leaves one network, one image disk and one machine behind.
set -uo pipefail
NET=$(vx network create --name cohort-x --json | tee /dev/stderr | jq -r .id)
IMG=$(vx disk from-image docker.io/library/python:3.12-alpine --name cohort-img --json | jq -r .id)
time vx disk wait "$IMG"
BOOT=$(vx disk copy "$IMG" --name x-boot --json | tee /dev/stderr | jq -r .id); vx disk wait "$BOOT" >/dev/null
vx machine create "$BOOT" --name x-1 --cpus 1 --memory 512M --net "eth0=${NET}" --wait --json -- sh -c 'while [ ! -f /run.sh ]; do sleep 0.2; done; exec sh /run.sh' | tee /tmp/m.json
M=$(jq -r .id /tmp/m.json)
echo; echo "--- get"; vx machine get "$M" --json
echo "--- fs help"; vx machine fs --help | sed -n 1,20p
echo "--- pause"; time vx machine pause "$M" --json; vx machine get "$M" --json | jq -c '{phase, wanted}'
echo "--- capture while paused"; time vx machine capture "$M" --name x-p --json | tee /tmp/p.json
P=$(jq -r .id /tmp/p.json); time vx point wait "$P"; vx point get "$P" --json
vx machine get "$M" --json | jq -c '{phase}'
echo "--- resume"; time vx machine resume "$M" --json | jq -c '{phase}'
echo "--- help bits"; vx machine pause --help | grep -- '--' ; vx machine remove --help | grep -- '--'; vx machine stop --help | grep -- '--'; vx point --help | sed -n 4,14p; vx machine exec --help | grep -- '--'
