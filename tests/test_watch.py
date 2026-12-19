"""Gemini watches a YouTube video itself and picks the clips: no audio download, no full transcript. Only each clip's
own stretch is fetched and transcribed for its captions. If Gemini can't watch it, the transcript way is used.
Runs against the code directly, with the network, downloads and speech model replaced. No key is needed."""
import json
import os
import sys
import tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-watch-")
os.environ["DATABASE_URL"] = ""
os.environ.update(PEAKCUT_AI_PROVIDER="gemini", PEAKCUT_AI_MODELS="model-a", PEAKCUT_AI_KEY="test-key-123456", PEAKCUT_AI_BASE_URL="")
sys.path.insert(0, ".")
from pathlib import Path  # noqa: E402
from unittest.mock import patch  # noqa: E402

import numpy as np  # noqa: E402

from studio import ai, auth, brain, config, ctx, db, jobs, media, transcribe  # noqa: E402

db.init()
fails = []


def check(name, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {extra}" if extra and not ok else ""))
    ok or fails.append(name)


class Reply:
    def __init__(self, status, data):
        self.status_code, self._data, self.text = status, data, json.dumps(data)

    def json(self):
        return self._data


URL = "https://www.youtube.com/watch?v=abc123"
ANSWER = []
seen = []
OPENED = [True]                # did Gemini really open the video (its tokens are counted as VIDEO)


def fake_post(url, json=None, headers=None, timeout=None, **_k):  # noqa: A002
    seen.append((url, json, timeout))
    kind = "VIDEO" if OPENED[0] else "TEXT"
    return Reply(200, {"candidates": [{"content": {"parts": [{"text": globals()["json"].dumps(ANSWER)}]}}],
                       "usageMetadata": {"promptTokenCount": 5000, "totalTokenCount": 5200,
                                         "promptTokensDetails": [{"modality": kind, "tokenCount": 4990}]}})


ai.httpx.post = fake_post


def clip(s, e, score=80, hook="WOW"):
    return {"start": s, "end": e, "score": score, "hook": hook, "title": "t", "description": "d", "hashtags": ["a"], "reason": "r"}


# ---- what is sent, and what comes back
ANSWER[:] = [clip(100, 300, 90), clip(110, 130, 85), clip(500, 505, 70), clip(-20, 10), clip(900, 950), clip(40, 30)]
u, _ = auth._create("watch@example.com", "W", password_hash="x")
with ctx.as_user(u.id):
    found, got = brain.watch_clips(URL, 800, "A title", "A channel", max_clips=6, min_len=15, max_len=60)
body = seen[-1][1]
part = body["contents"][0]["parts"][0]
check("the video goes to Gemini as its link", part == {"fileData": {"fileUri": URL, "mimeType": "video/mp4"}}, str(part))
check("a short video is watched in full detail", "mediaResolution" not in body["generationConfig"])
check("watching may take minutes", seen[-1][2] == brain.WATCH_TIMEOUT)
check("a clip too long is cut to the longest allowed", any(c["start"] == 100 and c["end"] == 160 for c in found), str(found))
check("a clip overlapping a better one is left out", not any(c["start"] == 110 for c in found))
check("a clip too short is given more time after it", any(c["start"] == 500 and c["end"] == 515 for c in found), str(found))
check("clips outside the video, or ending before they start, are left out",
      not any(c["start"] >= 800 or c["start"] < 0 or c["start"] == 40 for c in found), str(found))
check("clips come back in time order, tidied", [c["start"] for c in found] == [100, 500] and found[0]["hook"] == brain.hook_text("WOW"))
check("the model and tokens are kept", got == {"model": "model-a", "tokens": 5200}, str(got))

# with YouTube's transcript: it goes in the prompt, and each cut lands on a whole sentence
said = [{"w": ("plan." if i % 5 == 4 else "word"), "s": 100 + i * 0.5, "e": 100 + i * 0.5 + 0.4} for i in range(60)]
ANSWER[:] = [clip(101.2, 118.9)]
with ctx.as_user(u.id):
    found, _ = brain.watch_clips(URL, 800, max_clips=6, min_len=15, max_len=60, words=said)
text = seen[-1][1]["contents"][0]["parts"][1]["text"]
check("YouTube's transcript goes to the AI with its times", "<transcript>" in text and "[100.0] word" in text)
starts = [l["s"] - 0.15 for l in brain.make_lines(said)]
check("a watched clip starts where a line starts", any(abs(found[0]["start"] - s) < 0.01 for s in starts), str(found[0]))
check("a watched clip ends where a sentence ends",
      any(0 <= found[0]["end"] - x < 0.4 for x in brain.sentence_ends(said)), str(found[0]))

# the AI decides how many: a weak moment is never made into a clip; the three headings are kept to choose from
ANSWER[:] = [clip(100, 130, 80, "Best one"), clip(300, 330, 64), clip(500, 530, 40)]
ANSWER[0]["hooks"] = ["Other idea", "Best one", "", "Third idea 💀", "Fourth"]
with ctx.as_user(u.id):
    found, _ = brain.watch_clips(URL, 800, max_clips=6, min_len=15, max_len=60)
check("a moment scored under the bar is not made into a clip", [c["start"] for c in found] == [100], str(found))
check("the chosen heading comes first, then the other ideas, no empty or repeated one, at most four",
      found[0]["hook_options"] == ["Best one", "Other idea", "Third idea 💀", "Fourth"], str(found[0]["hook_options"]))
check("the most clips grows with the video's length, within 3 and 15",
      [brain.clip_cap(x) for x in (0, 300, 3600, 4 * 3600)] == [3, 3, 12, 15])

# Tell AI: the moments asked for are kept whatever their score, the best others are put aside
ANSWER[:] = [dict(clip(100, 130, 50, "Asked"), match=True), dict(clip(300, 330, 90, "Other"), match=False)]
with ctx.as_user(u.id):
    found, got = brain.watch_clips(URL, 800, max_clips=6, min_len=15, max_len=60, ask="the plane crash")
check("a watched video keeps the moments asked for", [c["hook"] for c in found] == ["Asked"], str(found))
check("...and puts the best others aside", [c["hook"] for c in got["spare"]] == ["Other"])
cfg = seen[-1][1]
check("...the note is in the prompt, and the answer has room for it", "the plane crash" in cfg["contents"][0]["parts"][1]["text"]
      and "match" in cfg["generationConfig"]["responseSchema"]["items"]["properties"])
check("without a note the answer format is as it was", "match" not in brain.SCHEMA["items"]["properties"])

OPENED[0] = False
try:
    with ctx.as_user(u.id):
        brain.watch_clips(URL, 800)
    check("an answer given without opening the video is not used", False)
except RuntimeError:
    check("an answer given without opening the video is not used", True)
OPENED[0] = True

ANSWER = {"highlights": [clip(10, 30)] + [clip(100 * i, 100 * i + 20) for i in range(1, 9)]}
with ctx.as_user(u.id):
    found, _ = brain.watch_clips(URL, 4 * 3600, max_clips=3, lo=150, hi=650)
check("a long video is watched in less detail, so it fits", seen[-1][1]["generationConfig"].get("mediaResolution") == "MEDIA_RESOLUTION_LOW")
check("an answer wrapped in an object is read, and only the chosen part is kept",
      len(found) == 3 and all(150 <= c["start"] and c["end"] <= 650 for c in found), str(found))
check("the prompt names the chosen part", "from 150 to 650 seconds" in seen[-1][1]["contents"][0]["parts"][1]["text"])

config.AI_PROVIDER = "openai"
check("only Gemini is said to watch videos", not ai.can_watch())
try:
    ai.call("model-a", "hi", brain.SCHEMA, video=URL)
    check("another service refuses to watch a video", False)
except ai.AIError:
    check("another service refuses to watch a video", True)
config.AI_PROVIDER = "gemini"
check("Gemini with a key can watch", ai.can_watch())


# ---- the whole video job: watched, each clip fetched alone, captions from that stretch only
def fake_piece(job, c):
    src = Path(job["dir"]) / "clips" / f"{c['id']}.src.mp4"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"x")
    c.update(src=str(src), src_offset=c["start"] - 8, src_end=c["end"] + 8)
    job.setdefault("width", 1920)
    job.setdefault("height", 1080)


made = []


def fake_render(job, c, words):
    made.append((c["id"], words))
    c.update(status="done", version=1)
    jobs.save(job)


def no_full_download(*_a, **_k):
    raise RuntimeError("full audio download")


info = {"kind": "video", "title": "Game night", "uploader": "Streamer", "duration": 1200.0, "is_live": False, "id": "abc123"}
ANSWER = [clip(100, 130), clip(400, 440)]
common = [patch.object(media, "info", lambda url: info), patch.object(media, "save_thumb", lambda *a, **k: False),
          patch.object(media, "download_audio", no_full_download), patch.object(jobs, "_piece_again", fake_piece),
          patch.object(media, "youtube_words", lambda url: None),
          patch.object(media, "extract_audio", lambda a, b: Path(b).write_bytes(b"w")),
          patch.object(media, "load_audio", lambda p: np.zeros(16000)),
          patch.object(transcribe, "model_ready", lambda *a, **k: True),
          patch.object(transcribe, "transcribe", lambda audio, *a, **k: [{"w": "hello", "s": 8.5, "e": 9.0}]),
          patch.object(jobs, "render_one", fake_render)]
for p in common:
    p.start()
with ctx.as_user(u.id):
    job = jobs.create({"type": "url", "url": URL + "&t=16s", "name": URL}, {}, enqueue=False)
    jobs._run_job(job)
check("Gemini gets the plain link, without the time in it",
      seen[-1][1]["contents"][0]["parts"][0]["fileData"]["fileUri"] == URL, str(seen[-1][1]["contents"][0]["parts"][0]))
check("the video is done without downloading its audio", job["status"] == "done" and job.get("transcript_from") == "gemini",
      str((job["status"], job.get("error"), job["ai"])))
check("every clip the AI picked is made", [c["id"] for c in job["clips"]] == ["clip01", "clip02"] and len(made) == 2, str(made))
check("each clip's captions come from its own stretch, at the right time",
      sorted(w[0]["s"] for _i, w in made) == [100.5, 400.5], str(made))
saved = json.loads((Path(job["dir"]) / "words.json").read_text(encoding="utf-8"))
check("the clips' words are saved, so a clip can be re-made later", [w["s"] for w in saved] == [100.5, 400.5], str(saved))
check("hashtags are added to the description", all("#" in c["description"] for c in job["clips"]))
check("the AI's model and tokens are on the video", job["ai"]["model"] == "model-a" and job["ai"]["tokens"] == 5200)

# Gemini can't watch it (private, too long...): the video stops and asks; the transcript way only when told to
with ctx.as_user(u.id), patch.object(brain, "watch_clips", side_effect=RuntimeError("HTTP 400 video unavailable")):
    job = jobs.create({"type": "url", "url": URL, "name": URL}, {}, enqueue=False)
    try:
        jobs._run_job(job)
        why = ""
    except RuntimeError as e:
        why = str(e)
check("when the AI can't watch the video, it stops and asks first",
      "could not watch" in why and job.get("watch_failed") is True, why)
with ctx.as_user(u.id), patch.object(brain, "watch_clips", side_effect=RuntimeError("HTTP 429 quota exceeded")):
    spent = jobs.create({"type": "url", "url": URL, "name": URL}, {}, enqueue=False)
    try:
        jobs._run_job(spent)
    except RuntimeError:
        pass
check("a used-up key does not offer the transcript way (it needs the same key)", spent.get("watch_failed") is False)
seen.clear()
job["options"]["no_watch"] = True                   # what POST /api/jobs/{jid}/read-transcript sets
with ctx.as_user(u.id):
    try:
        jobs._run_job(job)
        reached = False
    except RuntimeError as e:
        reached = "full audio download" in str(e)
check("told to, it reads the transcript without watching again", reached and not seen)

# Watched, nothing worth clipping: no empty transcript is saved, and "Clip anyway" reads it the transcript way
ANSWER[:] = []
with ctx.as_user(u.id):
    job = jobs.create({"type": "url", "url": URL, "name": URL}, {}, enqueue=False)
    jobs._run_job(job)
check("a watched video with nothing found saves no empty transcript",
      job["status"] == "done" and not job["clips"] and not (Path(job["dir"]) / "words.json").exists(), str(job["status"]))
seen.clear()
job["options"]["force"] = True                      # what POST /api/jobs/{jid}/clip-anyway sets
with ctx.as_user(u.id):
    try:
        jobs._run_job(job)
        reached = False
    except RuntimeError as e:
        reached = "full audio download" in str(e)
check("Clip anyway on a watched video reads it the transcript way, without watching again", reached and not seen)

# Not YouTube: never sent to be watched
seen.clear()
with ctx.as_user(u.id):
    job = jobs.create({"type": "url", "url": "https://www.twitch.tv/videos/123", "name": "x"}, {}, enqueue=False)
    try:
        jobs._run_job(job)
    except RuntimeError:
        pass
check("a Twitch video is not sent to be watched", not seen)
for p in common:
    p.stop()

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED")
sys.exit(1 if fails else 0)
