"""A new start or end for a clip: the Studio's page (stuRetime in web/index.html) has to move and drop the same things as
the server (clipstudio.shift), or what is on screen is not what gets saved. Needs node; skipped without it."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from studio import clipstudio  # noqa: E402

node = shutil.which("node")
if not node:
    print("SKIPPED: node is not installed")
    sys.exit(0)

page = (ROOT / "web" / "index.html").read_text(encoding="utf-8").replace("\r\n", "\n")
start = page.index("function stuRetime(")
retime = page[start:page.index("\n}\n", start) + 3]
work = {"texts": [{"text": "intro", "at": 1, "dur": 1}, {"text": "early", "at": 5, "dur": 3}, {"text": "late", "at": 20, "dur": 3}, {"text": "end", "at": 30, "dur": 2}],
        "effects": [{"kind": "zoom", "at": 6, "dur": 1}, {"kind": "flash", "at": 28, "dur": 1}],
        "range": [2, 31], "cuts": [[4, 5], [25, 27]], "over": True,
        "words": [{"w": "a", "s": 1.0, "e": 1.4}, {"w": "b", "s": 6.0, "e": 6.4}, {"w": "c", "s": 29.0, "e": 29.4}]}
# what the video says around the clip, on the video's own clock: a longer clip takes these in
SAID = [{"w": "before", "s": 96.0, "e": 96.4}, {"w": "inside", "s": 110.0, "e": 110.4}, {"w": "after", "s": 133.0, "e": 133.4}]
failed = []


def pick(d):
    return {"texts": [(t["text"], round(t["at"], 2), round(t["dur"], 2)) for t in d.get("texts") or []],
            "effects": [(e["kind"], round(e["at"], 2), round(e["dur"], 2)) for e in d.get("effects") or []],
            "range": [round(x, 2) for x in d["range"]] if d.get("range") else None,
            "cuts": [[round(a, 2), round(b, 2)] for a, b in d.get("cuts") or []],
            "words": [(w["w"], round(w["s"], 2), round(w["e"], 2)) for w in d.get("words") or []]}


for name, a, b in [("starts later", 105, 130), ("starts earlier", 95, 130), ("ends later", 100, 136), ("ends sooner", 100, 122), ("shorter at both ends", 106, 121)]:
    clip = {"start": 100, "end": 130, "lead": 3}
    clip["studio"] = clipstudio.clean(work, clip)
    drawn = dict(clip["studio"], start=100, end=130)
    script = f"const ED = {{raw: {json.dumps(SAID)}}};\n{retime}\nconsole.log(JSON.stringify(stuRetime({{lead: 3}}, {json.dumps(drawn)}, {a}, {b}).D))"
    got = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    if got.returncode:
        print(got.stderr[-600:])
        sys.exit(1)
    clip.update(start=a, end=b)
    want = pick(clipstudio.shift(clip, a - 100, b - a + 3, old=(100, 130), said=lambda: SAID))
    seen = pick(json.loads(got.stdout))
    ok = want == seen
    print(("PASS " if ok else "FAIL ") + f"a clip that {name}: page and server agree", "" if ok else f"\n  server {want}\n  page   {seen}")
    if not ok:
        failed.append(name)

print("\nALL PASSED" if not failed else f"\n{len(failed)} failed")
sys.exit(1 if failed else 0)
