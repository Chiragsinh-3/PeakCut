"""The Studio: a made clip edited further. Music from the library, a text layer, an effect and a cut are drawn onto the
clip; with "over" the captions and heading are drawn over the clip's plain picture; a clip made again keeps the
Studio's work; taking everything off brings the plain clip back. Real ffmpeg on a made-up video; no AI is called."""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-stu-"); os.environ["DATABASE_URL"] = ""
os.environ.setdefault("PEAKCUT_MIN_FREE_DISK_GB", "0.2")
sys.path.insert(0, ".")
from studio import brain, clipstudio, jobs, media, render, roman   # noqa: E402
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


from studio import config  # noqa: E402
config.FONTS_DIR.mkdir(parents=True, exist_ok=True)
import shutil  # noqa: E402
for f in Path("studio/fonts").glob("*.ttf"):
    shutil.copy(f, config.FONTS_DIR / f.name)
jobs.can_listen = lambda: False
brain.english_captions = lambda ws, *a, **k: ws
brain.fix_heard = lambda ws, *a, **k: ws

root = Path(tempfile.mkdtemp(prefix="pc-stu-job-")); (root / "clips").mkdir()
src = root / "source.mp4"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-f", "lavfi", "-i",
                "sine=frequency=440", "-t", "20", "-g", "30", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src)], check=True)
said = [{"w": "word", "s": 2.0 + i * 0.5, "e": 2.4 + i * 0.5} for i in range(30)]
(root / "words.json").write_text(json.dumps(said), encoding="utf-8")
clip = {"id": "clip01", "start": 3.0, "end": 11.0, "status": "queued", "title": "t", "description": "d", "hashtags": [], "hook": "A heading", "score": 90, "style": "bounce", "layout": "blur"}
job = {"id": "s1", "dir": str(root), "user": "u_local", "creator": None, "duration": 20.0, "width": 640, "height": 360, "status": "done", "title": "Video", "uploader": "x",
       "source_path": str(src), "source": {"type": "upload", "path": str(src)}, "options": {}, "clips": [clip]}
jobs._jobs["s1"] = job
jobs.save = lambda j: None


def length():
    return media.probe(root / "clips" / clip["file"])["duration"]


def export(settings):
    jobs.studio_export("s1", "clip01", settings)
    for _ in range(600):
        if clip["status"] == "done":
            return clip.get("studio_error") or ""
        time.sleep(0.2)
    return "never finished"


jobs.render_one(job, clip, said)
check("the clip is made", clip["status"] == "done", clip.get("error"))
plain = length()
song = clipstudio.library()["music"][0]["id"]
clipstudio.use_library_music(job, clip, song)
err = export({"music": {"vol": 30}, "cuts": [[2, 4]], "effects": [{"kind": "zoom", "at": 1, "dur": 1}], "look": "warm",
              "texts": [{"text": "Hello", "at": 0.5, "dur": 2}]})
check("music, a cut, an effect, a look and text are drawn on", not err, err)
check("the cut takes its seconds out", abs(length() - (plain - 2)) < 0.4, (plain, length()))
check("the plain clip is kept beside it", clipstudio.base(job, clip).is_file())

check("the captions' layer is asked for", jobs.request_layers("s1", "clip01") in ("making", "ready"))
for _ in range(600):
    if jobs.request_layers("s1", "clip01") == "ready":
        break
    time.sleep(0.2)
info = jobs.layers_info("s1", "clip01")
check("...made, with the words and where they go", info["file"] and info["words"] and info["cap_y"], info)
check("...and the page is told only that it is there", jobs.public(job)["clips"][0]["layers"] == {"file": info["file"], "ok": True})
err = export({"over": True, "words": info["words"], "hook": {"text": "New heading", "at": 1, "after": 3}})
check("captions and heading drawn by the Studio", not err, err)

clip["status"] = "queued"
jobs.render_one(job, clip, said)
check("a clip made again keeps the Studio's work", clip["status"] == "done" and clipstudio.has_work(clip) and not clip.get("studio_error"), clip.get("studio_error") or clip.get("error"))
clipstudio.drop_music(job, clip)
err = export({})
check("with everything taken off it's the plain clip again", not err and abs(length() - plain) < 0.3, (err, plain, length()))
check("its files go with it", "clip01.base.mp4" in clipstudio.files_of(clip))

# a clip that opens on its peak: the Studio's clock has those seconds first, and a new start leaves them where they are
clip.update(peak=clip["start"] + 4.5, status="queued"); clip.pop("layers", None)
jobs.render_one(job, clip, said)
lead = clip.get("lead") or 0
check("the seconds of the peak shown first are known", clip["status"] == "done" and lead >= 2 and abs(length() - plain - lead) < 0.4, (lead, length(), plain, clip.get("error")))
jobs._draw_layer(job, clip)
w = clip["layers"]["words"]
check("the Studio's words play the peak's first, then the clip's", w and w[0]["s"] < 1 and any(abs(x["s"] - lead) < 1.5 for x in w) and max(x["e"] for x in w) <= length() + 0.5, (lead, w[:3], w[-1:]))
check("its plain picture has the peak first too", abs(clipstudio.media.duration(root / "clips" / clip["layers"]["file"], 0) - plain - clip["lead"]) < 0.4, (plain, lead, clip["lead"]))
st = clipstudio.shift(dict(clip, studio={"sounds": [{"id": s_, "at": t, "vol": 100} for s_ in [clipstudio.library()["sounds"][0]["id"]] for t in (1.0, lead + 0.5, lead + 5)]}), 2, plain + lead - 2)
check("a new start moves what is on the clip, not what is on its peak", [x["at"] for x in st["sounds"]] == [1.0, round(lead + 3, 2)], st.get("sounds"))

print("\nALL PASS" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
