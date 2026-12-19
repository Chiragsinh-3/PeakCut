"""A style's own mark: it is kept when the look is tidied, and a clip gets its logo and small text unless a
campaign puts its own there."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from studio import ctx, jobs, render, templates   # noqa: E402

assert templates.clean_look({})["mark"] is None
assert templates.clean_look({"mark": {"text": " @me <b> ", "box": {"x": 900, "w": "no"}}})["mark"] == {
    "text": "@me b", "bar": False, "box": {"x": 100, "y": 62, "w": 10}}
# the health bar: ten blocks at the start, one by the last tenth, and only when the style asks
ass = render.build_ass([], 0.0, 20.0, "", "bounce", [], 300, 1380, bar=True)
blocks = [line.split(",") for line in ass.splitlines() if line.startswith("Dialogue: 1,") and "l 52 0" in line]
lit = lambda t_: sum(1 for b in blocks if "552DFF" in ",".join(b) and b[1] <= t_ < b[2])   # noqa: E731
assert [lit("0:00:00.50"), lit("0:00:10.50"), lit("0:00:19.50")] == [10, 5, 1]
assert "l 52 0" not in render.build_ass([], 0.0, 20.0, "", "bounce", [], 300, 1380)

with ctx.as_user("local_tester"):
    clip = {"look": templates.clean_look({"mark": {"text": "@me", "box": {"x": 20, "y": 30, "w": 12}}})}
    assert jobs.campaign_extras({}, clip) == {}
    assert jobs.campaign_extras({"id": "x"}, clip) == {"note": "@me"}       # no logo file yet
    f = templates.mark_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"png")
    assert jobs.campaign_extras({"id": "x"}, clip)["logo"] == {"path": str(f), "box": {"x": 20, "y": 30, "w": 12}}
    f.with_suffix(".gif").write_bytes(b"gif")                                  # a moving logo wins over a still one
    assert jobs.campaign_extras({"id": "x"}, clip)["logo"]["path"].endswith("mark.gif")
    _args, scale, at = render._logo({"path": "a.gif", "box": {"x": 50, "y": 62, "w": 10}}, 1)
    assert scale.startswith("[1:v]scale=w=108:h=-1") and at == "540-w/2:1190-h/2"
    assert jobs.campaign_extras({"id": "x"}, {"look": templates.clean_look({})}) == {}
print("ok   a style's mark")
