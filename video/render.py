"""Draws the video: every frame of scene.html through a browser, the spoken lines laid under it.
usage: render.py            -> cohort-demo.mp4
       render.py T1 T2 ...  -> frame-<T>.png for those seconds, to look at"""
import json, os, subprocess, sys
import imageio_ffmpeg
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); FPS = 30
N = json.load(open(os.path.join(HERE, "narration.json")))
ff = imageio_ffmpeg.get_ffmpeg_exe()
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", args=["--force-device-scale-factor=1"])
    page = b.new_page(viewport={"width": 1920, "height": 1080})
    page.goto("file:///" + os.path.join(HERE, "scene.html").replace("\\", "/"))
    total = page.evaluate("n => setup(n)", N)
    starts = page.evaluate("SC.map(s => s.start)")
    json.dump({"total": total, "events": page.evaluate("events()"),
               "scenes": [{"id": s["id"], "start": at, "dur": s["dur"]} for s, at in zip(N, starts)]},
              open(os.path.join(HERE, "timeline.json"), "w"), indent=1)
    if len(sys.argv) > 1:
        for T in sys.argv[1:]:
            page.evaluate("T => render(T)", float(T)); page.screenshot(path=os.path.join(HERE, f"frame-{T}.png"))
        print("total", total, "starts", starts); b.close(); sys.exit()
    silent = os.path.join(HERE, "silent.mp4")
    enc = subprocess.Popen([ff, "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-",
                            "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", silent], stdin=subprocess.PIPE)
    frames = int(total * FPS)
    for k in range(frames):
        page.evaluate("T => render(T)", k / FPS)
        enc.stdin.write(page.screenshot(type="jpeg", quality=95))
        if k % 300 == 0: print(k, "/", frames, flush=True)
    enc.stdin.close(); enc.wait(); b.close()
subprocess.run([sys.executable, os.path.join(HERE, "sound.py")], check=True)
ins, filt = [], []
for i, (s, at) in enumerate(zip(N, starts)):
    ins += ["-i", os.path.join(HERE, "audio", s["id"] + ".mp3")]
    filt.append(f"[{i + 1}:a]adelay={int(at * 1000)}:all=1[a{i}]")
k = len(N)
filt.append("".join(f"[a{i}]" for i in range(k)) + f"amix=inputs={k}:normalize=0,loudnorm=I=-15:TP=-1.5,aresample=44100[v]")
filt.append(f"[{k + 1}:a]volume=0.42[b];[v][b]amix=inputs=2:normalize=0:duration=longest,alimiter=limit=0.95[a]")
out = os.path.join(HERE, "cohort-demo.mp4")
subprocess.run([ff, "-y", "-loglevel", "error", "-i", silent, *ins, "-i", os.path.join(HERE, "bed.wav"), "-filter_complex", ";".join(filt),
                "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", out], check=True)
print("written", out, round(total, 1), "s")
