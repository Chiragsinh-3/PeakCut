"""What one person likes in their clips, learned from their 👍 and 👎 and from the headings they pick.

Every rating is kept in taste.json in their own folder. Nothing goes to the AI when they rate: once every
REBUILD_EVERY ratings, one small AI call turns the latest ones into a short note, and that note goes with every
clip search from then on (about 200 tokens, next to the 30,000 or so that watching a video takes)."""
import json
import threading
import time

from . import brain, config

REBUILD_EVERY = 10   # ratings between two notes
KEEP = 60            # the newest ratings kept; older ones are already in the note
KINDS = ("like", "dislike", "hook")
_lock = threading.Lock()


def _file(uid):
    return config.user_dir(uid) / "taste.json"


def _load(uid) -> dict:
    try:
        d = json.loads(_file(uid).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(uid, d):
    f = _file(uid)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def record(uid, kind, clip, key="", note="", was=""):
    """One rating: like or dislike a clip (with their own words why), or a heading picked over `was`.
    A clip rated again replaces its earlier rating."""
    if kind not in KINDS or not uid:
        return
    e = {"kind": kind, "key": key, "t": round(time.time()), "category": clip.get("category") or "",
         "score": clip.get("score") or 0, "hook": str(clip.get("hook") or "")[:80],
         "title": str(clip.get("title") or "")[:100], "note": str(note or "").strip()[:200], "was": str(was or "")[:80]}
    with _lock:
        d = _load(uid)
        ev = [x for x in d.get("events", []) if not (key and x.get("key") == key and kind != "hook" and x.get("kind") != "hook")]
        d["events"] = (ev + [e])[-KEEP:]
        d["count"] = int(d.get("count", 0)) + 1
        _save(uid, d)


def forget(uid, key):
    """A rating taken back."""
    if not uid:
        return
    with _lock:
        d = _load(uid)
        d["events"] = [x for x in d.get("events", []) if not (x.get("key") == key and x.get("kind") != "hook")]
        _save(uid, d)


def note(uid) -> str:
    """The note on what this person likes, written again first when enough new ratings came in. "" until then.
    If the AI can't be reached, the last note is used."""
    if not uid:
        return ""
    with _lock:
        d = _load(uid)
        due = len(d.get("events", [])) >= REBUILD_EVERY and int(d.get("count", 0)) - int(d.get("built_at", 0)) >= REBUILD_EVERY
        if due:
            try:
                d["note"] = brain.taste_note(d["events"])
                d["built_at"] = d["count"]
                _save(uid, d)
            except Exception:  # noqa: BLE001 - tried again with the next video
                pass
        return d.get("note") or ""


def summary(uid) -> dict:
    d = _load(uid)
    return {"ratings": len(d.get("events", [])), "note": d.get("note") or "",
            "next_in": max(0, REBUILD_EVERY - (int(d.get("count", 0)) - int(d.get("built_at", 0))))}
