#!/bin/bash
# Build virtax's control, worker, ingress and CLI from source on Ubuntu 24.04.
# usage: build.sh [SOURCE_DIR=~/virtax-src]     (a checkout of the fork; cloned at v0.1.27 if absent)
set -euo pipefail
SRC=${1:-$HOME/virtax-src}
if [ ! -d "$SRC/.git" ]; then
  git clone --depth 1 --branch v0.1.27 https://github.com/boxd-sh/virtax "$SRC"
fi
cd "$SRC"
export PATH="$HOME/.cargo/bin:$PATH"
if [ ! -f "$HOME/.virtax-setup-done" ]; then
  ./setup --release --without-go-modules
  # The worker's image code is Go: its modules are fetched once, from the public proxy.
  ./setup --go-modules
  touch "$HOME/.virtax-setup-done"
fi
# A release build as upstream makes it (fat LTO, one codegen unit) needs more memory than a 16 GB laptop has
# to spare beside a running cluster: LIGHT=1 turns both off. The programs behave the same and are larger.
if [ "${LIGHT:-1}" = 1 ]; then
  export CARGO_PROFILE_RELEASE_LTO=off CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
fi
time VIRTAX_RELEASE=${VIRTAX_RELEASE:-0.1.27} VIRTAX_COMMIT=$(git rev-parse HEAD) cargo build --release --locked -j${JOBS:-2} \
  --package virtax-control --package virtax-worker --package virtax-ingress --package virtax-cli
ls -la target/release/virtax-control target/release/virtax-worker target/release/virtax-ingress target/release/vx
target/release/virtax-control applies
