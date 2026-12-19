"""Which graphics card writes the video: NVIDIA until another is chosen, falling back to Intel and then the
processor, and the choice made in Settings is kept. No card needed: what the computer can do is pretended."""
import os
import sys
import tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-gpu-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_PUBLIC_URL="http://127.0.0.1:8765", PEAKCUT_UPDATE_CHECK="0")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient  # noqa: E402
from studio import db, render, server  # noqa: E402

db.init()
fails = []


def check(name, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {extra}" if extra and not ok else ""))
    ok or fails.append(name)


def order():
    return [w[0] for w in render.video_ways()]


web, H = TestClient(server.app, base_url="http://127.0.0.1:8765"), {"Origin": "http://127.0.0.1:8765"}
render._works.update(nvidia=True, intel=True)
check("NVIDIA until another card is chosen", render.gpu() == "nvidia" and order() == ["nvidia", "intel", "x264"], str(order()))
r = web.put("/api/render", json={"gpu": "intel"}, headers=H)
check("choosing Intel is kept, and leaves NVIDIA alone", r.status_code == 200 and r.json()["gpu"] == "intel" and order() == ["intel", "x264"], r.text[:200])
check("a card that isn't one is refused", web.put("/api/render", json={"gpu": "amd"}, headers=H).status_code == 400 and render.gpu() == "intel")
render.set_gpu("nvidia")
render._works.update(nvidia=False, intel=False)
check("with no card that works, the processor does it", order() == ["x264"], str(order()))
cmd = ["ffmpeg", "-ss", "1", "-i", "a.mp4", "-loop", "1", "-i", "p.png", "-ss", "2", "-i", "a.mp4", "o.mp4"]
check("the card reads the video, never the still pictures", render.reading(cmd, "a.mp4", ["-hwaccel", "cuda"])
      == ["ffmpeg", "-ss", "1", "-hwaccel", "cuda", "-i", "a.mp4", "-loop", "1", "-i", "p.png", "-ss", "2", "-hwaccel", "cuda", "-i", "a.mp4", "o.mp4"])

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED")
sys.exit(1 if fails else 0)
