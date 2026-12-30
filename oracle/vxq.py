"""Thin wrapper over the `vx` CLI: every call is one subprocess, timed, with JSON out."""
import json
import subprocess
import time


class VxError(RuntimeError):
    pass


def vx(*args, input=None, check=True, timeout=120):
    t0 = time.monotonic()
    p = subprocess.run(["vx", *args], input=input, capture_output=True, timeout=timeout)
    dt = time.monotonic() - t0
    if check and p.returncode != 0:
        raise VxError(f"vx {' '.join(args)} -> {p.returncode}: {p.stderr.decode()[-400:]}")
    return p.stdout.decode(), dt, p.returncode


def vxj(*args, **kw):
    # --json must come before a "--": what follows that belongs to the machine's command
    cut = args.index("--") if "--" in args else len(args)
    out, dt, _ = vx(*args[:cut], "--json", *args[cut:], **kw)
    return json.loads(out), dt


def exec_in(machine, *cmd, input=None, check=True, timeout=60):
    args = ["machine", "exec", machine]
    if input is not None:
        args.append("--input")
    out, dt, rc = vx(*args, "--", *cmd, input=input, check=check, timeout=timeout)
    return out, dt, rc
