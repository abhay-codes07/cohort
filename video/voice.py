"""Makes audio/<scene>.mp3 for every scene of narration.json and writes each one's length back into it."""
import asyncio, json, os, re, subprocess, sys
import edge_tts, imageio_ffmpeg
HERE = os.path.dirname(os.path.abspath(__file__))
VOICE = sys.argv[1] if len(sys.argv) > 1 else "en-US-AndrewMultilingualNeural"
ff = imageio_ffmpeg.get_ffmpeg_exe()
N = json.load(open(os.path.join(HERE, "narration.json")))
async def one(s):
    path = os.path.join(HERE, "audio", s["id"] + ".mp3")
    for attempt in range(6):
        try:
            await edge_tts.Communicate(s["text"], VOICE, rate="+4%").save(path)
            return
        except Exception as e:
            print(s["id"], "again:", type(e).__name__, flush=True); await asyncio.sleep(3 + 3 * attempt)
    raise SystemExit("no voice for " + s["id"])
async def main():
    for s in N:
        await one(s)
asyncio.run(main())
total = 0
for s in N:
    err = subprocess.run([ff, "-i", os.path.join(HERE, "audio", s["id"] + ".mp3")], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    s["dur"] = round(int(m[2]) * 60 + float(m[3]), 2); total += s["dur"]; print(s["id"], s["dur"])
print("total", round(total, 1))
json.dump(N, open(os.path.join(HERE, "narration.json"), "w"), indent=1)
