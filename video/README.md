# The video

`docs/cohort-demo.mp4` is drawn by code, one frame at a time, so every number on screen can be traced to
`results/`.

- `scene.html` draws the frame at a given second: a small 3D world on a canvas, and the words on top.
- `narration.json` holds the spoken lines and their lengths. The voice in the published video is ElevenLabs
  ("Brian"), made from these lines on the website and saved as `audio/<scene>.mp3`. `voice.py` makes a free
  stand-in voice with edge-tts for anyone who wants to render it again.
- `sound.py` synthesizes the music and the sounds (no samples).
- `render.py` puts it together: `python render.py` needs Chrome, `playwright`, `imageio-ffmpeg`, `numpy`, `scipy`.

The terminal scene replays real output of the test cluster; it says so on screen.
