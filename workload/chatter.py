#!/usr/bin/env python3
"""chatter: a workload whose state makes an inconsistent multi-machine cut detectable.

Every node keeps one TCP stream to every other node and sends numbered frames on it
as fast as it is allowed. For each peer it keeps two counters in memory only:

  sent[p]  frames it has decided to send to p   (incremented BEFORE the write)
  recv[p]  frames it has fully read from p      (incremented AFTER the read)

In any consistent cut of the group, recv_j[i] <= sent_i[j] for every ordered pair:
a frame cannot have been received before it was sent. A cut that captures i before
j, while i keeps running, breaks this, and the difference is the number of orphan
frames. Each frame also carries its number, so a receiver notices a gap or a repeat
if the streams are resumed from a restored cut.

A node that is started again (its machine stopped and started) begins a new life,
with every counter at zero. So that its peers' counters are not compared with
another life's, each stream opens with both ends telling their life, a random
number made when the process starts: a receiver that hears a new life from a peer
counts its frames from zero, and a sender that hears a new life from a peer counts
what it sends to it from zero. Each node's state says which lives its counters are
of, and two counters are compared only when both ends agree on both lives.

The node stops all traffic for good the moment it sees that it is running from a
point (virtax writes that to /sys/kernel/virtax/restored), so the counters read
after a start-from-point are the counters at the cut, plus at most one increment of
sent, which is the safe direction. Standard library only.

usage: chatter.py NAME PORT RATE peer1=addr1 peer2=addr2 ...
"""
import json
import os
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

RESTORED = "/sys/kernel/virtax/restored"
FRAME = struct.Struct("!QQ")  # frame number, sender's monotonic clock in ns
LIFE = struct.Struct("!Q")    # a process's life: a random number made at its start
PAD = b"x" * 48               # frames are 64 bytes on the wire


def restored_now():
    try:
        with open(RESTORED) as f:
            return f.read().strip()
    except OSError:
        return "absent"


class Node:
    def __init__(self, name, port, rate, peers):
        self.name, self.port, self.rate, self.peers = name, port, rate, peers
        self.born = restored_now()
        self.life = int.from_bytes(os.urandom(8), "big") >> 1 or 1
        self.to_life = {p: 0 for p in peers}     # the life of p that sent[p] counts frames to
        self.from_life = {p: 0 for p in peers}   # the life of p that recv[p] counts frames from
        self.frozen = False            # set once, when a start-from-point is seen
        self.thaw = False              # set by /resume: keep going after a restore
        self.sent = {p: 0 for p in peers}
        self.recv = {p: 0 for p in peers}
        self.gaps = {p: 0 for p in peers}      # frames out of order or missing
        self.resets = {p: 0 for p in peers}    # streams that ended or failed
        self.connects = {p: 0 for p in peers}
        self.max_stall_ns = 0          # longest pause seen between two own ticks
        self.started = time.time()

    def halted(self):
        if self.frozen and not self.thaw:
            return True
        if not self.frozen and restored_now() != self.born:
            self.frozen = True
            return not self.thaw
        return False

    # ---- sending ---------------------------------------------------------
    def sender(self, peer, addr):
        gap = 1.0 / self.rate if self.rate > 0 else 0
        while True:
            if self.halted():
                time.sleep(0.05)
                continue
            try:
                s = socket.create_connection((addr, self.port), timeout=3)
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.sendall(self.name.encode().ljust(32, b"\0") + LIFE.pack(self.life))
                (theirs,) = LIFE.unpack(self.read_exact(s, LIFE.size))
                s.settimeout(None)
                if theirs != self.to_life[peer]:
                    # the peer was started again (or this is the first stream): count from zero
                    self.to_life[peer] = theirs
                    self.sent[peer] = 0
                self.connects[peer] += 1
            except OSError:
                time.sleep(0.2)
                continue
            try:
                while True:
                    if self.halted():
                        time.sleep(0.05)
                        continue
                    n = self.sent[peer]
                    self.sent[peer] = n + 1          # decide first, then write
                    if self.halted():
                        # the cut fell between the look above and here: frame n was never written, so
                        # it is not counted, whichever side of the count the cut fell on
                        self.sent[peer] = n
                        continue
                    s.sendall(FRAME.pack(n, time.monotonic_ns()) + PAD)
                    if gap:
                        time.sleep(gap)
            except OSError:
                self.resets[peer] += 1
                # the frame numbered n may or may not have left: the stream is gone,
                # so the next stream starts a new count on the receiver's side too
                time.sleep(0.2)

    # ---- receiving -------------------------------------------------------
    def serve(self):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", self.port))
        srv.listen(64)
        while True:
            c, _ = srv.accept()
            threading.Thread(target=self.receiver, args=(c,), daemon=True).start()

    def read_exact(self, c, n):
        buf = b""
        while len(buf) < n:
            part = c.recv(n - len(buf))
            if not part:
                raise OSError("closed")
            buf += part
        return buf

    def receiver(self, c):
        peer = None
        try:
            peer = self.read_exact(c, 32).rstrip(b"\0").decode()
            if peer not in self.recv:
                c.close()
                return
            (theirs,) = LIFE.unpack(self.read_exact(c, LIFE.size))
            if theirs != self.from_life[peer]:
                # the peer was started again (or this is its first stream): count from zero
                self.from_life[peer] = theirs
                self.recv[peer] = 0
            c.sendall(LIFE.pack(self.life))
            expect = None
            while True:
                data = self.read_exact(c, 64)
                while self.halted():
                    time.sleep(0.05)
                if self.from_life[peer] != theirs:
                    # a stream left over from the peer's life before: its frames are not counted
                    c.close()
                    return
                n, _ = FRAME.unpack(data[:16])
                if expect is not None and n != expect:
                    self.gaps[peer] += 1
                expect = n + 1
                self.recv[peer] += 1
        except OSError:
            if peer in self.resets:
                self.resets[peer] += 1

    # ---- own clock: how long was this machine held still? ----------------
    def ticker(self):
        last = time.monotonic_ns()
        while True:
            time.sleep(0.001)
            now = time.monotonic_ns()
            if now - last > self.max_stall_ns:
                self.max_stall_ns = now - last
            last = now

    def state(self):
        # looked at here too: a sender blocked in a write since before the cut (its peer was held still for
        # long, and its buffer filled) never comes round to look, and the node would not know it was restored
        self.halted()
        return {
            "name": self.name, "born": self.born, "restored": restored_now(),
            "frozen": self.frozen, "thaw": self.thaw,
            "life": self.life, "to_life": self.to_life, "from_life": self.from_life,
            "sent": self.sent, "recv": self.recv, "gaps": self.gaps,
            "resets": self.resets, "connects": self.connects,
            "max_stall_ms": self.max_stall_ns / 1e6,
            "uptime_s": round(time.time() - self.started, 3),
            "now_ns": time.monotonic_ns(),
        }


def main():
    name, port, rate = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
    peers = dict(a.split("=", 1) for a in sys.argv[4:])
    node = Node(name, port, rate, peers)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/resume":
                node.thaw = True
            elif self.path == "/stall-reset":
                node.max_stall_ns = 0
            body = json.dumps(node.state()).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    threading.Thread(target=node.serve, daemon=True).start()
    threading.Thread(target=node.ticker, daemon=True).start()
    for p, a in peers.items():
        threading.Thread(target=node.sender, args=(p, a), daemon=True).start()
    HTTPServer(("127.0.0.1", port + 1), H).serve_forever()


if __name__ == "__main__":
    main()
