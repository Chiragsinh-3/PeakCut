"""Picking what to clip and what to post first: "Find videos to clip" searches YouTube for a game's newest long videos
(fastest-growing first, one search per game shared for hours, at most 10 new searches a day so uploads keep YouTube's
allowance), each time PeakCut picks posts the best clip waiting (Post next, then 👍, then score), and every post
credits where the clip came from. YouTube is replaced by stand-ins, so nothing leaves this machine."""
import json
import os
import sys
import tempfile
import time

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-picks-")
os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
from studio import accounts, auth, creators, ctx, db, jobs, posting, rising  # noqa: E402

db.init()
fails = []


def check(name, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {extra}" if extra and not ok else ""))
    ok or fails.append(name)


class Resp:
    def __init__(self, body):
        self.status_code, self._b, self.text = 200, body, json.dumps(body)

    def json(self):
        return self._b


u, _ = auth._create("picks@example.com", "P", password_hash="x")
ctx.set_uid(u.id)

# ---- finding videos
try:
    rising.find("  ")
    check("an empty game is refused", False)
except ValueError:
    check("an empty game is refused", True)
try:
    rising.find("Valorant")
    check("without a YouTube channel it says to connect one", False)
except ValueError as e:
    check("without a YouTube channel it says to connect one", "Connect a YouTube channel" in str(e))

acc = {"id": "yt_a", "platform": "youtube", "name": "Ch", "added": 0, "access_token": "t", "expires": time.time() + 999}
accounts._put(acc)
iso = lambda h: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - h * 3600))  # noqa: E731
calls = []


def fake_get(url, params=None, **k):
    calls.append((url, dict(params or {})))
    if "search" in url:
        return Resp({"items": [
            {"id": {"videoId": "slowslowslo"}, "snippet": {"title": "Old &amp; slow", "channelTitle": "A", "publishedAt": iso(40), "liveBroadcastContent": "none"}},
            {"id": {"videoId": "fastfastfas"}, "snippet": {"title": "Fast", "channelTitle": "B", "publishedAt": iso(2), "liveBroadcastContent": "none"}},
            {"id": {"videoId": "livelivelive"[:11]}, "snippet": {"title": "Live", "channelTitle": "C", "publishedAt": iso(1), "liveBroadcastContent": "live"}}]})
    return Resp({"items": [{"id": "slowslowslo", "statistics": {"viewCount": "4000"}, "status": {"license": "creativeCommon"}},
                           {"id": "fastfastfas", "statistics": {"viewCount": "3000"}, "status": {"license": "youtube"}}]})


real_get = accounts.httpx.get
accounts.httpx.get = fake_get
r = rising.find("Valorant", clipped={"slowslowslo"})
ids = [v["id"] for v in r["videos"]]
check("fastest-growing first, live streams left out", ids == ["fastfastfas", "slowslowslo"], str(ids))
check("a video its creator lets anyone reuse is marked", r["videos"][1]["cc"] and not r["videos"][0]["cc"])
check("a video already clipped says so, and titles read normally",
      r["videos"][1]["clipped"] and not r["videos"][0]["clipped"] and r["videos"][1]["title"] == "Old & slow")
n = len(calls)
rising.find("valorant")
check("the same game again within hours costs no new search", len(calls) == n)
rising.find("Valorant", cc=True)
check("only free to reuse asks YouTube for Creative Commons videos, as its own search",
      calls[-2][1].get("videoLicense") == "creativeCommon" and len(calls) == n + 2)
n = len(calls)
rising._used[1] = rising.FIND_PER_DAY
try:
    rising.find("Fortnite")
    check("past the day's searches it says so instead of using up the upload allowance", False)
except ValueError as e:
    check("past the day's searches it says so instead of using up the upload allowance", "used up" in str(e) and len(calls) == n)
check("...and a game already searched today still shows", rising.find("Valorant")["videos"])
accounts.httpx.get = real_get

# ---- the best clip waiting takes each time PeakCut picked
job = jobs.create({"type": "url", "url": "https://www.youtube.com/watch?v=fastfastfas", "name": "x"}, {}, enqueue=False)
job["clips"] = [{"id": f"c{i}", "title": f"T{i}", "score": s, "status": "done", "rating": 0} for i, s in enumerate((70, 90, 60))]
a, b, c = (posting.enqueue(job, cl, ["yt_a"])[0] for cl in job["clips"])
check("queued clips are spread out, a few a day", b["due_at"] - a["due_at"] >= creators.DEFAULTS["post_gap_min"] * 60 - 1 and a["auto"])
t_a, t_b = a["due_at"], b["due_at"]
with posting._lock:
    got = posting._best_for(a)
check("the first free time goes to the highest score waiting", got is b and b["due_at"] == t_a and a["due_at"] == t_b)
job["clips"][2]["rating"] = 1
check("a clip you 👍 goes before a higher score", posting._rank(c) > posting._rank(b))
posting.first(a["id"])
check("Post next puts a clip ahead of everything", posting._rank(a) > posting._rank(c))
posting.move(c["id"], time.time() + 86400)
with posting._lock:
    check("a time you picked by hand is kept", posting._best_for(c) is c)

# ---- every post credits where the clip came from
src = "https://www.youtube.com/watch?v=fastfastfas"
check("no streamer: the original video is credited", posting._caption({"description": "D"}, dict(creators.DEFAULTS, name="clips"), src) == "D\n\n🎮 Original video: " + src)
check("a streamer is credited by name and channel",
      posting._caption({}, {"name": "Kai", "channels": {"youtube": "https://www.youtube.com/@kai"}}, src) == "🎮 Clip from Kai: https://www.youtube.com/@kai")
check("your own line replaces the credit", posting._caption({}, {"name": "Kai", "post_footer": "Mine", "channels": {"youtube": "x"}}, src) == "Mine")

# ---- copyrighted music heard in a clip: a warning, and the back of the queue
from studio import brain  # noqa: E402

base = {"score": 80, "hook": "H", "title": "T", "description": "", "hashtags": [], "reason": "r"}
check("the AI's music flag is kept on the clip", brain._tidy(dict(base, music=True), 0, 30)["music"] is True)
check("only a real yes counts as music", brain._tidy(dict(base, music="yes"), 0, 30)["music"] is False and brain._tidy(base, 0, 30)["music"] is False)
job["clips"][1]["music"] = True
check("a clip with music goes after one without, whatever its score", posting._rank(c) > posting._rank(b))

# ---- private first: YouTube's copyright check runs before anyone can see the clip
check("a channel connected before can't be checked, and is asked to reconnect",
      not accounts.can_check(acc) and accounts.list_accounts()[0]["detail"] == accounts.RECONNECT)
acc2 = dict(acc, id="yt_b", scopes="https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.force-ssl")
accounts._put(acc2)
check("a channel connected now can be checked", accounts.can_check(acc2))




accounts.httpx.get = lambda *a, **k: Resp({"items": [
    {"id": "clean000001", "status": {"uploadStatus": "processed"}, "contentDetails": {}},
    {"id": "block000001", "status": {"uploadStatus": "processed"}, "contentDetails": {"regionRestriction": {"blocked": ["DE", "US"]}}},
    {"id": "most0000001", "status": {"uploadStatus": "processed"}, "contentDetails": {"regionRestriction": {"allowed": ["JP"]}}},
    {"id": "rejected001", "status": {"uploadStatus": "rejected", "rejectionReason": "copyright"}, "contentDetails": {}}]})
got = accounts.youtube_check(acc2, ["clean000001", "block000001", "most0000001", "rejected001", "gone0000001"])
check("YouTube's check is read: clean, blocked, rejected, gone", [got[k][0] for k in ("clean000001", "block000001", "most0000001", "rejected001", "gone0000001")]
      == ["clean", "blocked", "blocked", "rejected", "deleted"], str(got))
accounts.httpx.put = lambda *a, **k: Resp({"status": {"privacyStatus": "private"}})
try:
    accounts.youtube_publish(acc2, "clean000001")
    check("an app Google keeps private says so instead of pretending", False)
except RuntimeError as e:
    check("an app Google keeps private says so instead of pretending", "audit" in str(e))
accounts.httpx.get = real_get

sent = []
real_up = accounts.youtube_upload
accounts.youtube_upload = lambda a_, path, t, d, tags, privacy, **kw: (sent.append(privacy), ("vidcheck001", "https://youtu.be/x"))[1]
job2 = jobs.create({"type": "url", "url": src, "name": "y"}, {}, enqueue=False)
job2["clips"] = [{"id": "k1", "title": "K", "score": 90, "status": "done", "file": "k1.mp4"}, {"id": "k2", "title": "K2", "score": 90, "status": "done", "file": "k2.mp4"}]
p1 = posting.enqueue(job2, job2["clips"][0], ["yt_b"], now=True)[0]
p2 = posting.enqueue(job2, job2["clips"][1], ["yt_a"], now=True)[0]
posting._post(p1)
posting._post(p2)
check("a public clip goes up private on a channel that can be checked, as before on one that can't",
      sent == ["private", "public"] and p1["checking"] and not p2["checking"], str(sent))
accounts.youtube_upload = real_up

posting._gone_at[0] = time.time()
real_states, real_check, real_pub = accounts.youtube_states, accounts.youtube_check, accounts.youtube_publish
accounts.youtube_states = lambda a_, ids: {i: ("processed", "") for i in ids}
posting.check_processing()
check("once YouTube has processed it, it waits for the copyright check, still private",
      p1["status"] == "posting" and p1.get("check_at", 0) > time.time() and p2["status"] == "posted")
asked = []
accounts.youtube_check = lambda a_, ids: (asked.append(ids), {i: ("clean", "") for i in ids})[1]
posting.check_processing()
check("YouTube isn't asked again while the check has its time", not asked)
p1["check_at"] = time.time() - 1
published = []
accounts.youtube_publish = lambda a_, vid: published.append(vid)
posting.check_processing()
check("a clip the check found nothing in goes public", p1["status"] == "posted" and published == ["vidcheck001"] and not p1["checking"])

p3 = dict(p1, id="p3", status="posting", processing=True, checking=True, check_at=time.time() - 1, remote_id="vidblock001")
posting._posts.append(p3)
accounts.youtube_check = lambda a_, ids: {i: ("blocked", "blocked in 2 countries") for i in ids}
posting.check_processing()
check("a clip with someone else's content stays private and says why", p3["status"] == "failed" and p3["kept_private"]
      and "stays private" in p3["error"] and len(published) == 1, str(p3.get("error")))
accounts.youtube_states, accounts.youtube_check, accounts.youtube_publish = real_states, real_check, real_pub

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED")
sys.exit(1 if fails else 0)
