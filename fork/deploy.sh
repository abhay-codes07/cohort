#!/bin/bash
# Put the fork's control, worker, ingress and vx in place of the release's on this single node, keeping the release's
# beside them as *.stock, and let the cluster raise its rules without the usual hour's wait.
# usage: deploy.sh [SOURCE_DIR=~/virtax-src]        undo: deploy.sh --stock
set -euo pipefail
SRC=${1:-$HOME/virtax-src}
BIN=/usr/local/bin
UNITS="virtax-ingress virtax-worker virtax-storage virtax-control"
VX=$(command -v vx)

if [ "$SRC" = --stock ]; then
  sudo systemctl stop $UNITS
  for p in virtax-control virtax-worker virtax-ingress; do [ -f $BIN/$p.stock ] && sudo cp $BIN/$p.stock $BIN/$p; done
  [ -f "$VX.stock" ] && cp "$VX.stock" "$VX"
  sudo systemctl start virtax-control virtax-storage virtax-worker virtax-ingress
  echo "the release's programs are back; a cluster already at rules 16 cannot be followed by them"
  exit 0
fi

for p in virtax-control virtax-worker virtax-ingress; do
  [ -f $BIN/$p.stock ] || sudo cp -p $BIN/$p $BIN/$p.stock
done
[ -f "$VX.stock" ] || cp -p "$VX" "$VX.stock"

# raise_after = 0 in [common] of every node configuration that has the section
for f in $(sudo sh -c 'ls /etc/virtax/*.toml'); do
  if sudo grep -q '^\[common\]' "$f" && ! sudo grep -q '^raise_after' "$f"; then
    sudo cp -p "$f" "$f.stock"
    sudo sed -i '/^\[common\]/a raise_after = 0' "$f"
    echo "raise_after = 0 set in $f"
  fi
done

sudo systemctl stop $UNITS
sudo install -m 755 "$SRC/target/release/virtax-control" $BIN/virtax-control
sudo install -m 755 "$SRC/target/release/virtax-worker" $BIN/virtax-worker
sudo install -m 755 "$SRC/target/release/virtax-ingress" $BIN/virtax-ingress
install -m 755 "$SRC/target/release/vx" "$VX"
sudo systemctl start virtax-control
sleep 3
sudo systemctl start virtax-storage virtax-worker virtax-ingress
sleep 5
systemctl is-active $UNITS | tr '\n' ' '; echo
$BIN/virtax-control applies
