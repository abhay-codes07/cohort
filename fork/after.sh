#!/bin/bash
# Run inside the build machine after replay.sh has written the fixtures: the replay test, the fork's own
# cluster tests, then the release build of the four binaries.
set -uo pipefail
cd "${SRC:-$HOME/virtax-src}"
export PATH="$HOME/.cargo/bin:/usr/local/go/bin:$PATH" CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS="${JOBS:-2}"
echo "== replay"
cargo test --locked -p virtax-cluster --test sixteenth_replay -- --nocapture 2>&1 | grep -v '^\s*Compiling' | tail -14
echo "== together"
cargo test --locked -p virtax-cluster --lib together_tests 2>&1 | grep -v '^\s*Compiling' | tail -24
echo "== release"
bash ~/cohort/fork/build.sh 2>&1 | grep -v '^\s*Compiling' | tail -30
echo "== done"
