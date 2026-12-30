#!/bin/bash
# Remove every machine, point, disk and network whose name starts with "cohort-" or "x-": what this project's runs made.
# Prints what it removes. Never touches anything else on the cluster.
set -uo pipefail
mine='select((.name // "") | test("^(cohort-|x-)"))'
vx machine list --json | jq -r ".machines[] | $mine | [.id,.name,.phase] | @tsv" | while IFS=$'\t' read -r id name phase; do
  echo "machine $name ($phase)"
  [ "$phase" = paused ] && vx machine resume "$id" --wait >/dev/null 2>&1
  [ "$phase" != stopped ] && vx machine stop "$id" --force --wait >/dev/null 2>&1
  vx machine remove "$id" --disks boot >/dev/null 2>&1 || echo "  could not remove $id"
done
vx point list --json | jq -r ".points[] | $mine | [.id,.name] | @tsv" | while IFS=$'\t' read -r id name; do
  echo "point $name"; vx point remove "$id" >/dev/null 2>&1 || echo "  could not remove $id"
done
vx disk list --json | jq -r ".disks[] | $mine | [.id,.name] | @tsv" | while IFS=$'\t' read -r id name; do
  echo "disk $name"; vx disk remove "$id" >/dev/null 2>&1 || echo "  could not remove $id"
done
vx network list --json | jq -r ".networks[] | $mine | [.id,.name] | @tsv" | while IFS=$'\t' read -r id name; do
  echo "network $name"; vx network remove "$id" >/dev/null 2>&1 || echo "  could not remove $id"
done
rm -f ~/.cohort-state.json
echo "left: $(vx machine list --json | jq '.machines|length') machines, $(vx point list --json | jq '.points|length') points, $(vx disk list --json | jq '.disks|length') disks"
