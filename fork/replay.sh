#!/bin/bash
# Run inside the build machine, in the fork's source tree (default ~/virtax-src).
# Writes the sixteenth replay's fixtures and runs the tests that read them:
#   1. this build writes the logs at rules 15 (cluster/tests/sixteenth-replay/seed-N.log, starts);
#   2. stock v0.1.27, checked out on its own, applies them and writes what it came to (seed-N.rules-15);
#   3. this build's replay test compares itself with that, change by change.
# Then the fork's own cluster tests for captures together.
set -euo pipefail
cd "${SRC:-$HOME/virtax-src}"
export PATH="$HOME/.cargo/bin:/usr/local/go/bin:$PATH" CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS="${JOBS:-2}"
git rev-parse --verify -q v0.1.27^{commit} >/dev/null || git fetch --depth 1 origin tag v0.1.27
echo "== 1. write the logs"
VIRTAX_WRITE_SIXTEENTH_REPLAY=1 cargo test --locked -p virtax-cluster --test sixteenth_replay the_kept_log 2>&1 | grep -v '^\s*Compiling' | tail -6
echo "== 2. stock v0.1.27 applies them"
bash cluster/tests/sixteenth-replay/make v0.1.27 2>&1 | grep -v '^\s*Compiling' | tail -6
rm -rf target/sixteenth-replay-base
echo "== 3. the replay test"
cargo test --locked -p virtax-cluster --test sixteenth_replay -- --nocapture 2>&1 | grep -v '^\s*Compiling' | tail -14
echo "== 4. the fork's cluster tests for captures together"
cargo test --locked -p virtax-cluster --lib together_tests 2>&1 | grep -v '^\s*Compiling' | tail -22
echo "== done"
