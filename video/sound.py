"""Makes bed.wav, the music and the sounds under the voice, from timeline.json (written by render.py).
Everything is synthesized here: no samples, nothing downloaded."""
import json, os, wave
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); SR = 44100
tl = json.load(open(os.path.join(HERE, "timeline.json")))
TOTAL, EV, SC = tl["total"], tl["events"], tl["scenes"]
n = int(TOTAL * SR); t = np.arange(n) / SR; rng = np.random.default_rng(7)
def env(length, a, r):                      # attack and release, seconds
    m = int(length * SR); e = np.ones(m); k = int(a * SR); e[:k] = np.linspace(0, 1, k) ** 2; k = int(r * SR); e[-k:] *= np.linspace(1, 0, k) ** 2; return e
def lowpass(x, alpha):
    from scipy.signal import lfilter
    return lfilter([alpha], [1, alpha - 1], x)
def note(f, length, bright=0.5):
    m = int(length * SR); tt = np.arange(m) / SR; x = np.zeros(m)
    for h, a in ((1, 1), (2, .5 * bright), (3, .33 * bright), (4, .2 * bright * bright)):
        for det in (-0.4, 0.4): x += a * np.sin(2 * np.pi * (f * h + det) * tt + rng.uniform(0, 6.28))
    return x / 4
bed = np.zeros(n)
def put(x, at, gain=1.0):
    i = int(at * SR)
    if i < 0: x = x[-i:]; i = 0
    if i >= n: return
    x = x[: n - i]; bed[i:i + len(x)] += x * gain
# the music: four chords that turn, darker for the problem, brighter and with a pulse from the change onwards
turn = next(s["start"] for s in SC if s["id"] == "s4")
A, F, C, G = [110, 164.81, 220, 261.63], [87.31, 174.61, 220, 261.63], [130.81, 196, 261.63, 329.63], [98, 196, 246.94, 293.66]
Am2, Dm, E = [110, 164.81, 220, 261.63], [73.42, 146.83, 220, 293.66], [82.41, 164.81, 207.65, 246.94]
bar = 5.6; k = 0; at = 0.0
while at < TOTAL:
    chord = ([Am2, Dm, Am2, E] if at < turn - bar / 2 else [C, G, A, F])[k % 4]; bright = .25 if at < turn else .6
    for f in chord: put(note(f, bar + 1.6, bright) * env(bar + 1.6, 1.6, 1.8), at, .16)
    put(np.sin(2 * np.pi * chord[0] / 2 * np.arange(int((bar + 1) * SR)) / SR) * env(bar + 1, 1.2, 1.4), at, .22)
    if at >= turn - .1:                     # the pulse: the chord's notes, plucked
        for q in range(8):
            f = chord[1 + q % 3] * 2; m = int(.5 * SR); tt = np.arange(m) / SR
            put(np.sin(2 * np.pi * f * tt) * np.exp(-tt * 7) * (1 - np.exp(-tt * 400)), at + q * bar / 8, .09)
    at += bar; k += 1
bed = lowpass(bed, .12)
# quieter under the voice
duck = np.ones(n)
for s in SC: duck[int(s["start"] * SR): int((s["start"] + s["dur"]) * SR)] = .5
duck = lowpass(lowpass(duck, 1 / (.12 * SR)), 1 / (.12 * SR)); bed *= duck
def sfx(kind):
    if kind == "whoosh": m = int(.7 * SR); x = lowpass(rng.normal(0, 1, m), .08) * np.exp(-((np.arange(m) / m - .55) ** 2) / .03); return x * .9
    if kind == "shutter": m = int(.16 * SR); x = np.zeros(m); c = rng.normal(0, 1, int(.012 * SR)); x[:len(c)] = c; j = int(.07 * SR); x[j:j + len(c)] += c * .8; return np.diff(x, prepend=0) * .8
    if kind == "freeze": m = int(1.6 * SR); tt = np.arange(m) / SR; x = sum(np.sin(2 * np.pi * f * tt) * np.exp(-tt * d) for f, d in ((1760, 3), (2637, 4), (3520, 5), (5274, 7))) * .16; x += np.sin(2 * np.pi * (90 * tt - 28 * tt * tt).clip(0)) * np.exp(-tt * 5) * .7; return x
    if kind == "hit": m = int(1.1 * SR); tt = np.arange(m) / SR; return np.sin(2 * np.pi * (58 * tt - 9 * tt * tt)) * np.exp(-tt * 4) * 1.1 + lowpass(rng.normal(0, 1, m), .05) * np.exp(-tt * 14) * .7
    if kind == "crash": m = int(.8 * SR); tt = np.arange(m) / SR; ph = 2 * np.pi * np.cumsum(300 * np.exp(-tt * 3.5) + 50) / SR; return lowpass(rng.normal(0, 1, m), .3) * np.exp(-tt * 7) * .6 + np.sign(np.sin(ph)) * np.exp(-tt * 5) * .22
    if kind == "good":
        m = int(.9 * SR); tt = np.arange(m) / SR; x = np.zeros(m)
        for j, f in enumerate((1046.5, 1318.5, 1568)): d = int(j * .09 * SR); x[d:] += np.sin(2 * np.pi * f * tt[: m - d]) * np.exp(-tt[: m - d] * 5) * .22
        return x
    if kind == "bad": m = int(.45 * SR); tt = np.arange(m) / SR; return (np.sign(np.sin(2 * np.pi * 98 * tt)) + np.sign(np.sin(2 * np.pi * 104 * tt))) * np.exp(-tt * 6) * .16
    if kind == "tick": m = int(.03 * SR); tt = np.arange(m) / SR; return np.sin(2 * np.pi * 1400 * tt) * np.exp(-tt * 160) * .35
    if kind == "key": m = int(.02 * SR); return np.diff(rng.normal(0, 1, m), prepend=0) * np.exp(-np.arange(m) / m * 6) * .25
    if kind == "blip": m = int(.14 * SR); tt = np.arange(m) / SR; return np.sin(2 * np.pi * 880 * tt) * np.exp(-tt * 22) * .3
    if kind == "rise": m = int(1.8 * SR); tt = np.arange(m) / SR; return np.sin(2 * np.pi * np.cumsum(200 + 700 * (tt / 1.8) ** 2) / SR) * (tt / 1.8) ** 2 * np.exp(-((tt - 1.8).clip(-.05, 0) * -60)) * .18
    raise SystemExit("no sound for " + kind)
for e in EV: put(sfx(e["kind"]), e["t"], e.get("v", 1) * .5)
fade = env(TOTAL + .1, 1.0, 2.0)[:n]; bed[:len(fade)] *= fade
bed = np.tanh(bed * 1.4) / 1.4; bed /= max(np.abs(bed).max(), 1e-9); bed *= .8
with wave.open(os.path.join(HERE, "bed.wav"), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((bed * 32767).astype("<i2").tobytes())
print("bed.wav", round(TOTAL, 1), "s,", len(EV), "sounds")
