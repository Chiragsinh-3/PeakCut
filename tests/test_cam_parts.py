"""The webcam part by part: an edited video moves the webcam about, fills the screen with it or takes it away, so one
clip can have a webcam box for each part. Checks what the page may send, how samples become parts, the ffmpeg graph,
and real renders of a small made-up video. Needs ffmpeg; no key."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-cam-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_PUBLIC_URL="http://127.0.0.1:8765", PEAKCUT_UPDATE_CHECK="0")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from studio import auth, ctx, db, facecam, jobs, render, server, templates  # noqa: E402

db.init()
fails = []


def check(name, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {extra}" if extra and not ok else ""))
    ok or fails.append(name)


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def length(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(p)], capture_output=True, text=True).stdout
    return float(json.loads(out)["format"]["duration"])


def colour(p, t, x, y):
    """The colour of one spot of a video at second t."""
    ff("-ss", str(t), "-i", str(p), "-frames:v", "1", str(root / "spot.png"))
    return Image.open(root / "spot.png").convert("RGB").getpixel((x, y))


BOX, SMALL = {"x": 0.75, "y": 0.1, "w": 0.2, "h": 0.3}, {"x": 0.0, "y": 0.0, "w": 0.1, "h": 0.1}
root = Path(os.environ["PEAKCUT_DATA"])

# ---- samples into parts
A, A2, B = (1100.0, 200.0, 130), (1110.0, 205.0, 135), (200.0, 200.0, 130)
runs = facecam.group([0, 1, 2, 3, 4, 5, 6], [None, A, A2, A, "full", "full", B], 0, 7)
check("neighbouring samples with the same webcam are one part", [r["idx"] for r in runs] == [[0], [1, 2, 3], [4, 5], [6]], str(runs))
check("parts cover the whole clip, one after another", runs[0]["s"] == 0 and runs[-1]["e"] == 7 and all(a["e"] == b["s"] for a, b in zip(runs, runs[1:])))
check("a turned head (one sample with no face) is not a part of its own", len(facecam.group([0, 1, 2], [A, None, A2], 0, 3)) == 1)
face = lambda x, y, w: (int(x - w / 2), int(y - w / 2), w, w)                                  # noqa: E731
cam = face(1100, 200, 130)
labels = facecam._labels([[cam], [cam, face(600, 300, 60)], [cam], [face(600, 300, 60)], [face(600, 400, 400)], []])
check("a face seen in the game once or twice is not the webcam", labels[3] is None and labels[1][0] == 1100, str(labels))
check("a big face is the streamer filling the screen", labels[4] == "full" and labels[5] is None, str(labels))

# ---- parts onto the clip's own clock
parts = [{"s": 10, "e": 12, "box": BOX}, {"s": 12, "e": 14, "box": None}]
check("no parts: one box for the whole clip, as before", render.cam_windows(None, 10, 16) is None and render.cam_windows([], 10, 16) is None)
check("each part on the clip's clock; none without a webcam; the rest keeps the usual box",
      render.cam_windows(parts, 10, 16, SMALL) == [(0, 2, BOX), (4, 6, SMALL)], str(render.cam_windows(parts, 10, 16, SMALL)))
moved = render._parts_moved(parts, 13, 14, 10, 14, 1)
check("hook first: the parts follow the moment shown first, then the clip",
      [(p["s"], p["e"], p["box"]) for p in moved] == [(0, 1, None), (1, 3, BOX), (3, 5, None)], str(moved))
look = templates.clean_look(templates.get("b-react")["look"])
check("the smallest webcam decides the video quality",
      render.needed_height(look, {"x": 0, "y": 0, "w": 0.6, "h": 0.6}, parts=[{"s": 0, "e": 1, "box": SMALL}, {"s": 1, "e": 2, "box": None}])
      > render.needed_height(look, {"x": 0, "y": 0, "w": 0.6, "h": 0.6}))

# ---- the ffmpeg graph
plan = lambda b: dict(render.cam_plan(look["cam"], b, 1920, 1080))                             # noqa: E731
two = dict(plan(BOX), parts=[(0, 2, plan(BOX)), (4, 6, plan(SMALL))])
fc = render.cam_filter(two, "blur", 608, hide=True, ins=[(1, None), (2, None)])
for a, b, p in two["parts"]:
    check(f"the part {a}-{b} s cuts its own box, only during its own time",
          f"crop={p['sw']}:{p['sh']}:{p['sx']}:{p['sy']}" in fc and f"enable='between(t,{a:.2f},{b:.2f})'[g" in fc, fc)
check("the small webcam in the game is smudged part by part", fc.count("delogo=") == 2 and fc.count("delogo=") == fc.count(":enable='between(t,0.00,2.00)',delogo") + 1, fc)
check("a webcam that fills the picture is not smudged", render._part_hide(look["cam"], facecam.FULL, 1920, 1080) == "")

# ---- a real render: red where the webcam is, then green there; blue everywhere else
src = root / "src.mp4"
ff("-f", "lavfi", "-i", "color=blue:s=640x360:r=30:d=8", "-f", "lavfi", "-i", "sine=f=300:d=8", "-vf",
   "drawbox=x=480:y=36:w=128:h=108:color=red:t=fill:enable='lt(t,4)',drawbox=x=0:y=180:w=160:h=120:color=lime:t=fill:enable='gte(t,4)'",
   "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src))
LOW = {"x": 0.0, "y": 0.5, "w": 0.25, "h": 0.33}
red, green = (lambda c: c[0] > 180 and c[1] < 90), (lambda c: c[1] > 180 and c[0] < 90)
clip = {"start": 1.0, "end": 7.0, "hook": "", "look": look, "cam_parts": [{"s": 1, "e": 3, "box": BOX}, {"s": 3, "e": 4, "box": None}, {"s": 4, "e": 7, "box": LOW}]}
got = root / "out" / render.render_clip(src, root / "out", "parts", clip, [], 640, 360)["file"]
at = (540, 260)                                   # the middle of the style's webcam circle
seen = [colour(got, t, *at) for t in (1.0, 2.5, 4.5)]
check("a clip with webcam parts is made, with the right length", abs(length(got) - 6.0) < 0.3, str(length(got)))
check("each part shows its own webcam, and the part without one shows none", red(seen[0]) and not red(seen[1]) and not green(seen[1]) and green(seen[2]), str(seen))
# the edit is at 4.0 s; the parts change a picture or two too late there, as a split by hand can be
got = root / "out" / render.render_clip(src, root / "out", "late", dict(clip, cam_parts=[{"s": 1, "e": 4.04, "box": BOX}, {"s": 4.04, "e": 7, "box": LOW}]), [], 640, 360)["file"]
near = [colour(got, 2.8 + i / 30, *at) for i in range(12)]
rate = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=avg_frame_rate", "-of", "csv=p=0", str(got)], capture_output=True, text=True).stdout.strip()
check("on the channel's colour the clip still runs at full speed, not the 25 pictures a second of a still", rate == f"{render.config.OUT_FPS}/1", rate)
check("an edit a little before or after the split never flashes the wrong place in the webcam", all(red(c) or green(c) for c in near), str(near))
got = root / "out" / render.render_clip(src, root / "out", "hook", dict(clip, peak=5.5), [], 640, 360)["file"]
tease = length(got) - 6.0
check("hook first: the opening shows the webcam of the moment it shows", tease > 1 and green(colour(got, 0.5, *at)) and red(colour(got, tease + 1, *at)), str(tease))
got = root / "out" / render.render_clip(src, root / "out", "none", dict(clip, cam_parts=[{"s": 1, "e": 7, "box": None}]), [], 640, 360)["file"]
check("no webcam in the whole clip still makes it", abs(length(got) - 6.0) < 0.3 and not red(colour(got, 1, *at)))

# ---- a cam whose streamer looks away is still there; a cam that is gone is not
import numpy as np  # noqa: E402
rng = np.random.default_rng(1)
room = rng.integers(0, 255, (facecam.FH, facecam.FW), dtype=np.uint8)
def shot(cam):                                    # noqa: E302 - the game moves; the cam's room stays, its middle (the face) moves
    f = rng.integers(0, 255, room.shape, dtype=np.uint8)
    if cam:
        f[60:300, 900:1200] = room[60:300, 900:1200]
        f[120:240, 1000:1100] = rng.integers(0, 255, (120, 100), dtype=np.uint8)
    return f
face = {"x": 940 / 1280, "y": 90 / 720, "w": 220 / 1280, "h": 180 / 720}
check("no face for a while, but the cam's room is still there: still the cam", facecam._still_there([shot(True) for _ in range(5)], [shot(True) for _ in range(3)], face))
check("the cam is gone: no cam", not facecam._still_there([shot(True) for _ in range(5)], [shot(False) for _ in range(3)], face))

# ---- found while the clip is made, and kept on it
found, usual = [], {"x": 0.7, "y": 0.05, "w": 0.28, "h": 0.35}
real_find, real_box, real_kept = jobs.find_cam_parts, jobs._cam_box, jobs.kept_source
jobs.find_cam_parts = lambda job, c, *a: [dict(p) for p in found]
jobs._cam_box, jobs.kept_source = lambda *a: usual, lambda job, c: (src, 0.0)
vid, cut = {"kind": "video"}, {"start": 10.0, "end": 16.0}
found[:] = [{"s": 10.0, "e": 12, "box": BOX}, {"s": 12, "e": 15.98, "box": None}]
check("a webcam that moves is kept part by part, for the whole clip", jobs._auto_cam(vid, None, cut) == [{"s": 10.0, "e": 12, "box": BOX}, {"s": 12, "e": 16.0, "box": None}])
found[:] = [{"s": 10.0, "e": 16, "box": {"x": 0.8, "y": 0.15, "w": 0.1, "h": 0.2}}]
check("one that stays put keeps the whole webcam, not only the face", jobs._auto_cam(vid, None, cut)[0]["box"] == usual)
check("a live stream, or a webcam set by hand for the streamer, is left as it is", jobs._auto_cam({"kind": "live"}, None, cut) == [] == jobs._auto_cam(vid, {"cam": BOX, "cam_auto": False}, cut))
found[:] = [{"s": 10.0, "e": 16, "box": None}]
check("no face anywhere: the usual way", jobs._auto_cam(vid, None, cut) == [])
jobs.find_cam_parts, jobs._cam_box, jobs.kept_source = real_find, real_box, real_kept

# ---- what the page may send
with ctx.as_user(auth.local_user().id):
    j = jobs.create({"type": "file", "path": "", "name": "v.mp4"}, {"template": "b-react"}, enqueue=False)
    one = {"id": "clip01", "start": 101.0, "end": 107.0, "src": str(src), "src_offset": 100.0, "src_end": 108.0, "status": "done", "version": 1,
           "hook": "", "title": "T", "description": "", "hashtags": [], "score": 80, "look": look, "template": "b-react", "style": "bounce", "layout": "blur"}
    j.update(status="done", width=640, height=360, duration=200, clips=[one])
    jobs.save(j)
web = TestClient(server.app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 5000))
H = {"Origin": "http://127.0.0.1:8765"}
url = f"/api/jobs/{j['id']}/clips/clip01"
queued = []
jobs._q.put = lambda item: queued.append(item)


def sent(parts):
    return web.post(url + "/render", json={"cam_parts": parts}, headers=H).status_code


P = lambda s, e, box=None: {"s": s, "e": e, "box": box}                                         # noqa: E731
bad = {"not a list": "x", "a part that isn't one": [5], "no times": [{"box": None}], "text for a time": [P("101", 103)],
       "outside the clip": [P(100, 103)], "past the clip's end": [P(105, 109)], "backwards": [P(104, 102)],
       "overlapping": [P(101, 104), P(103, 106)], "not in order": [P(104, 106), P(101, 103)],
       "a box outside the picture": [P(101, 103, dict(BOX, x=0.9))], "a box below zero": [P(101, 103, dict(BOX, y=-0.1))],
       "a box with no size": [P(101, 103, dict(BOX, w=0))], "a box that isn't one": [P(101, 103, "full")], "true for a number": [P(101, 103, dict(BOX, w=True))],
       "more than 30 parts": [P(101 + i * 0.1, 101.1 + i * 0.1) for i in range(31)]}
for name, v in bad.items():
    code = sent(v)
    check(f"refused: {name}", code == 400 and not queued and "cam_parts" not in one, str(code))
raw = web.post(url + "/render", content='{"cam_parts": [{"s": NaN, "e": 103, "box": null}]}', headers=dict(H, **{"Content-Type": "application/json"}))
check("refused: a time that is not a number (NaN)", raw.status_code in (400, 422) and not queued, str(raw.status_code))

pic = web.get(url + "/frame.jpg?t=102")
check("the page gets a picture of the original video", pic.status_code == 200 and pic.content[:2] == b"\xff\xd8", str(pic.status_code))
check("a time that isn't one, or a clip that isn't there, is refused", [web.get(url + "/frame.jpg?t=nan").status_code, web.get(url.replace("clip01", "clip99") + "/frame.jpg").status_code] == [400, 404])
vid = web.get(url + "/source.mp4", headers={"Range": "bytes=0-99"})
check("the edit screen can play the original video, and jump about in it", vid.status_code == 206 and vid.content == src.read_bytes()[:100], str(vid.status_code))
check("the page knows where that video starts, and never where the file is", (lambda c: c["src_offset"] == 100.0 and "src" not in c)(jobs.public(j)["clips"][0]))
one["heard"] = {"a": 100.0, "b": 108.0, "lang": "en", "words": [{"w": "Hello", "s": 100.5, "e": 100.9}]}
check("the preview gets the clip's own words for its captions", web.get(url + "/words").json() == {"words": [{"w": "Hello", "s": 100.5, "e": 100.9}]})
one.pop("heard")
if facecam._cv2():
    wide = web.post(url + "/cam/find", json={"start": 100, "end": 108}, headers=H).json()["parts"]
    check("the video around the clip can be looked at too, for a longer clip; odd times are ignored", (wide[0]["s"], wide[-1]["e"]) == (100, 108)
          and web.post(url + "/cam/find", json={"start": "x", "end": -1}, headers=H).json()["parts"] == [P(101, 107)], str(wide))
    r = web.post(url + "/cam/find", json={}, headers=H)
    check("looking for the webcam covers the clip, in the video's own time, and changes no webcam choice",
          r.status_code == 200 and r.json()["parts"] == [P(101, 107)] and "cam_parts" not in one, r.text[:200])
    looked, facecam.parts = facecam.parts, lambda *a: []          # a second search would find nothing and fail
    again = web.post(url + "/cam/find", json={}, headers=H)
    facecam.parts = looked
    check("opening the clip again uses the answer already found", again.status_code == 200 and again.json() == r.json(), again.text[:200])

good = [P(101, 103, BOX), P(103, 104), P(104, 107, LOW)]
check("good parts are saved and the clip is made again", sent(good) == 200 and one["cam_parts"] == good and queued == [("clip", j["id"], "clip01")], str(one.get("cam_parts")))
jobs._q.put = lambda item: None
with ctx.as_user(auth.local_user().id):
    jobs.render_one(j, one, [])
f = Path(j["dir"]) / "clips" / "clip01.mp4"
check("made again from the kept piece: the parts land on the right seconds", one["status"] == "done" and red(colour(f, 1.0, *at)) and green(colour(f, 4.5, *at)), str(one.get("error")))
seen = []
made, render.render_clip = render.render_clip, lambda src, out, name, local, *a, **k: seen.append(local["look"]["cam_style"]["hide"]) or {"file": "clip01.mp4", "cover": "clip01.jpg"}
hidden = dict(look, cam_style=dict(look["cam_style"], hide=True))
with ctx.as_user(auth.local_user().id):
    for v in (None, False, True, "yes"):
        one.update(look=hidden, status="done", cam_parts=[]); one.pop("cam_hide", None)
        if v is not None:
            jobs.request_render(j["id"], "clip01", {"cam_hide": v})
        jobs.render_one(j, one, [])
render.render_clip = made
one.update(look=look, status="done"); one.pop("cam_hide")
check("the small webcam's blur is the style's choice until the person picks, then theirs", seen == [True, False, True, False], str(seen))
check("no style blurs the small webcam by itself", not any((x["look"].get("cam_style") or {}).get("hide") for x in templates.BUILTIN))
asked = []
real_auto, jobs._auto_cam = jobs._auto_cam, lambda *a: asked.append(1) or [P(101, 107, BOX)]
made, render.render_clip = render.render_clip, lambda src, out, name, local, *a, **k: seen.append(local["cam_parts"]) or {"file": "clip01.mp4", "cover": "clip01.jpg"}
one.pop("cam_parts")
with ctx.as_user(auth.local_user().id):
    jobs.render_one(j, one, [])
    jobs.render_one(j, one, [])
render.render_clip, jobs._auto_cam = made, real_auto
check("the first time a clip is made its webcam is found, used and kept; after that it is the person's to change", asked == [1] and one["cam_parts"] == [P(101, 107, BOX)] and seen[-1] == seen[-2] == [P(1, 7, BOX)], str(seen[-2:]))
check("an empty list goes back to one webcam for the whole clip", sent([]) == 200 and one["cam_parts"] == [])
one.update(start=101.0, end=107.0, studio={}, status="done", heard={"a": 100.0, "b": 108.0, "lang": "en", "words": [{"w": "Early", "s": 100.2, "e": 100.6}, {"w": "Hello", "s": 101.5, "e": 101.9}]})
one.pop("lead", None)
mine = {"over": True, "words": [{"w": "Mine", "s": 1.5, "e": 1.9}]}
r = web.post(url + "/render", json={"start": 100.0, "studio": mine}, headers=H)
got = [(w["w"], w["s"]) for w in one["studio"].get("words") or []]
check("one Save: what the page sends with a new length is already placed, and is kept as sent", r.status_code == 200 and got == [("Mine", 1.5)], f"{r.status_code} {got}")
one.update(start=101.0, end=107.0, status="done", studio={"over": True, "words": [{"w": "Mine", "s": 0.5, "e": 0.9}]})
jobs.request_render(j["id"], "clip01", {"start": 100.0})     # not through the page's route: that allows only so many in a few minutes
got = [(w["w"], w["s"]) for w in one["studio"].get("words") or []]
check("a longer clip moves the saved Studio work along, and the added seconds get captions", got == [("Early", 0.2), ("Mine", 1.5)], str(got))
one.update(start=101.0, end=107.0, status="done", studio={"texts": [{"text": "keep", "at": 1, "dur": 1}, {"text": "past", "at": 5, "dur": 1}], "range": [0, 6]})
one.pop("lead", None)
jobs.request_render(j["id"], "clip01", {"end": 104.0})
left = [t["text"] for t in one["studio"].get("texts") or []]
check("a shorter end takes away what no longer fits, and the exported part ends with the clip", left == ["keep"] and one["studio"].get("range") == [0, 3.0], f"{left} {one['studio'].get('range')}")
src.unlink()
check("without the original video, the page is told in plain words", web.post(url + "/cam/find", json={}, headers=H).status_code == 400 and web.get(url + "/frame.jpg?t=102").status_code == 404
      and web.get(url + "/source.mp4").status_code == 404)

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED")
sys.exit(1 if fails else 0)
