"""Hook first: a clip opens on its peak (the payoff, about 3 seconds), then plays from its start.
Renders a small made-up video for real. Needs ffmpeg; no key."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-hook-")
os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
from studio import brain, config, jobs, render  # noqa: E402

fails = []


def check(name, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {extra}" if extra and not ok else ""))
    ok or fails.append(name)


def length(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(p)],
                         capture_output=True, text=True).stdout
    return float(json.loads(out)["format"]["duration"])


words = [{"w": f"w{i}", "s": float(i), "e": i + 0.6} for i in range(14)]

# ---- which stretch is shown first
check("no peak, no teaser", render.tease_span(words, None, 2, 12) is None)
check("a peak right at the start is not shown twice", render.tease_span(words, 4, 2, 12) is None)
check("a teaser starts on a whole word and finishes the word being said",
      render.tease_span(words, 8.2, 2, 12) == (8.0, 11.6), str(render.tease_span(words, 8.2, 2, 12)))
check("a teaser never runs past the clip's end", render.tease_span(words, 10.5, 2, 12)[1] <= 12)
check("a peak late in a word starts the teaser on the next word, not half a word",
      render.tease_span(words, 8.5, 2, 12)[0] == 8.6, str(render.tease_span(words, 8.5, 2, 12)))
talk = [{"w": w, "s": round(10 + i * 0.35, 2), "e": round(10.35 + i * 0.35, 2)} for i, w in enumerate(
    "Dolores! Dolores idhar ko actually rone ko aayega. Main jhoot nahi bol raha.".split())]
check("a teaser ends where a sentence ends, never halfway through one",
      render.tease_span(talk, 10.0, 2, 30) == (10.0, 12.8), str(render.tease_span(talk, 10.0, 2, 30)))
check("with no talking, a teaser runs its longest: the action is the payoff",
      render.tease_span([], 10.0, 2, 30) == (10.0, 14.5), str(render.tease_span([], 10.0, 2, 30)))
check("quiet after the last sentence, the teaser runs on to show what happens",
      render.tease_span(talk[:8], 10.0, 2, 30) == (10.0, 14.5), str(render.tease_span(talk[:8], 10.0, 2, 30)))

# ---- the AI's peak is kept only when it is inside the clip
base = {"score": 80, "hook": "x", "title": "t", "description": "d", "hashtags": [], "reason": "r"}
check("a peak inside the clip is kept", brain._tidy(dict(base, peak=20), 10, 40)["peak"] == 20)
check("a peak outside the clip is dropped", brain._tidy(dict(base, peak=50), 10, 40)["peak"] is None)
check("a peak at the very start is dropped", brain._tidy(dict(base, peak=11), 10, 40)["peak"] is None)
check("no peak is fine", brain._tidy(base, 10, 40)["peak"] is None)
said = [{"w": w, "s": 10.0 + i, "e": 10.5 + i} for i, w in enumerate(
    "so I got this for your business >> Oh my god. Are you serious? thank you son".split())]
check("the peak is found by the words quoted for it, not the AI's time",
      brain._tidy(dict(base, peak=16, peak_quote="Oh my god, are you serious"), 10, 40, words=said)["peak"] == 18.0,
      str(brain._tidy(dict(base, peak=16, peak_quote="Oh my god, are you serious"), 10, 40, words=said)["peak"]))
check("a quote that isn't there leaves the AI's time",
      brain._tidy(dict(base, peak=16, peak_quote="nothing like this at all"), 10, 40, words=said)["peak"] == 16)

# ---- the option
check("hook first is on by default", jobs.DEFAULTS["hook_first"] is True)
check("hook first can be turned off", jobs.clean_options({"hook_first": False}) == {"hook_first": False})
try:
    jobs.clean_options({"hook_first": "yes"})
    check("hook first must be on or off", False)
except ValueError:
    check("hook first must be on or off", True)

# ---- made for real: the teaser, then the whole clip
config.FONTS_DIR.mkdir(parents=True, exist_ok=True)
root = Path(os.environ["PEAKCUT_DATA"])
src = root / "source.mp4"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=14",
                "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=44100:duration=14",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(src)], check=True)
clip = {"start": 2.0, "end": 10.0, "hook": "He did not see that coming", "style": "bounce", "layout": "blur"}
plain = render.render_clip(src, root / "out", "plain", clip, words, 320, 180)
teased = render.render_clip(src, root / "out", "teased", dict(clip, peak=6.0), words, 320, 180)
a, b = render.tease_span(words, 6.0, 2.0, 10.0)
check("without a peak the clip is as long as it was cut", abs(length(root / "out" / plain["file"]) - 8.0) < 0.3,
      str(length(root / "out" / plain["file"])))
check("with a peak it is the teaser plus the whole clip",
      abs(length(root / "out" / teased["file"]) - (8.0 + b - a)) < 0.3, str((length(root / "out" / teased["file"]), a, b)))
ass = (root / "out" / "teased.ass").read_text(encoding="utf-8")
check("captions follow the teaser and the clip", "W6" in ass.upper() and "W2" in ass.upper())

real_run = render.run


def join_fails(cmd, *a, **k):
    if any("concat=n=2" in str(x) for x in cmd):
        raise RuntimeError("ffmpeg failed: made up for the test")
    return real_run(cmd, *a, **k)


render.run = join_fails
try:
    n = length(root / "out" / render.render_clip(src, root / "out", "nojoin", dict(clip, peak=6.0), words, 320, 180)["file"])
except Exception as e:  # noqa: BLE001
    n = str(e)[:200]
finally:
    render.run = real_run
check("when the teaser can't be joined on, the clip is still made without it", isinstance(n, float) and abs(n - 8.0) < 0.3, str(n))

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED")
sys.exit(1 if fails else 0)
