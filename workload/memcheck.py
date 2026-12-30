#!/usr/bin/env python3
"""memcheck: does this machine's memory keep what was written to it?

Keeps SLOTS blocks of 1 MiB, each filled with one known byte. In a loop it checks a
random block against its byte, frees it and allocates a fresh one, so the guest keeps
handing pages back to its kernel and taking them again. Prints one JSON line a second;
a block that reads back wrong is counted, with how many of its bytes were zero.
"""
import json
import random
import sys
import time

SLOTS = int(sys.argv[1]) if len(sys.argv) > 1 else 96
MIB = 1 << 20
blocks = [bytes([i % 251 + 1]) * MIB for i in range(SLOTS)]
bad = zero_bytes = checks = 0
t0 = last = time.time()
while True:
    i = random.randrange(SLOTS)
    want = i % 251 + 1
    b = blocks[i]
    if b.count(want) != MIB:
        bad += 1
        zero_bytes += b.count(0)
    checks += 1
    blocks[i] = None
    del b
    blocks[i] = bytes([want]) * MIB
    if time.time() - last >= 1:
        last = time.time()
        print(json.dumps({"t": round(last - t0, 1), "checks": checks, "bad": bad, "zero_bytes": zero_bytes}), flush=True)
