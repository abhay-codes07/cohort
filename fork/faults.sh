#!/bin/bash
# A worker with faults put into its captures together on purpose, to show what the second meeting is for.
# The faults exist only in a build made with the worker's `together-faults` feature; the worker that
# deploy.sh installs has none.
#
#   faults.sh build                 build that worker beside the plain one (target/release/virtax-worker.faults)
#   faults.sh on DELAY_MS           run it: one machine of every group is paused DELAY_MS late; the others wait for it
#   faults.sh on DELAY_MS no-held   the same, and no machine waits: each runs again once its own point is taken
#   faults.sh off                   the plain worker again
#
# With the second meeting a late machine costs the others a longer pause and the cut stays consistent.
# Without it the others run again while the late one still runs, and what they send it then is in its
# point and not in theirs: orphan frames, which the oracle counts.
set -euo pipefail
SRC=${SRC:-$HOME/virtax-src}
BIN=/usr/local/bin
DROPIN=/etc/systemd/system/virtax-worker.service.d/together-faults.conf
export PATH="$HOME/.cargo/bin:$PATH"

restart() {
  sudo systemctl daemon-reload
  sudo systemctl restart virtax-worker
  sleep 6
  systemctl is-active virtax-worker
}

case "${1:-}" in
  build)
    cd "$SRC"
    [ -f target/release/virtax-worker.plain ] || cp -p target/release/virtax-worker target/release/virtax-worker.plain
    if [ "${LIGHT:-1}" = 1 ]; then
      export CARGO_PROFILE_RELEASE_LTO=off CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
    fi
    VIRTAX_RELEASE=${VIRTAX_RELEASE:-0.1.27} VIRTAX_COMMIT=$(git rev-parse HEAD) cargo build --release --locked \
      -j"${JOBS:-2}" --package virtax-worker --features virtax-worker/together-faults
    cp -p target/release/virtax-worker target/release/virtax-worker.faults
    cp -p target/release/virtax-worker.plain target/release/virtax-worker
    ls -la target/release/virtax-worker.faults target/release/virtax-worker.plain
    ;;
  on)
    delay=${2:?the delay in milliseconds}
    sudo mkdir -p "$(dirname "$DROPIN")"
    {
      echo "[Service]"
      echo "Environment=VIRTAX_TOGETHER_FAULT_DELAY_MS=$delay"
      if [ "${3:-}" = no-held ]; then echo "Environment=VIRTAX_TOGETHER_FAULT_NO_HELD_MEETING=1"; fi
    } | sudo tee "$DROPIN" >/dev/null
    sudo install -m 755 "$SRC/target/release/virtax-worker.faults" $BIN/virtax-worker
    restart
    sudo systemctl show virtax-worker -p Environment | tr ' ' '\n' | grep FAULT
    echo "faults on: one machine of every group is paused $delay ms late${3:+, and nobody waits for it}"
    ;;
  off)
    sudo rm -f "$DROPIN"
    plain="$SRC/target/release/virtax-worker.plain"
    [ -f "$plain" ] || plain="$SRC/target/release/virtax-worker"
    sudo install -m 755 "$plain" $BIN/virtax-worker
    restart
    echo "faults off: the plain worker runs"
    ;;
  *)
    sed -n '2,9p' "$0"; exit 2 ;;
esac
