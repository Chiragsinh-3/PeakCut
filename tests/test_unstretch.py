"""A word the AI stretched over a gap doesn't stay on screen: the speech model's words fill the stretch."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from studio.jobs import unstretched   # noqa: E402

w = lambda t, s, e: {"w": t, "s": s, "e": e}   # noqa: E731
heard = [w("you.", 1.0, 1.4), w("You", 1.4, 11.6), w("know,", 11.6, 21.8), w("human", 21.8, 22.2)]
said = [w("She", 9.0, 9.2), w("was", 9.2, 9.6), w("human", 21.8, 22.2)]
assert [x["w"] for x in unstretched(heard, said)] == ["you.", "She", "was", "human"]
assert [(x["w"], x["e"]) for x in unstretched(heard, [])] == [("you.", 1.4), ("You", 2.4), ("know,", 12.6), ("human", 22.2)]
assert unstretched(heard[:1], said) == heard[:1]
left_out = [w(t, 30 + i, 30.5 + i) for i, t in enumerate("we love you sister".split())]
assert [x["w"] for x in unstretched([w("part", 20.0, 20.4)], left_out)] == ["part", "we", "love", "you", "sister"]
assert [x["w"] for x in unstretched([w("a", 20.0, 20.4), w("b", 40.0, 40.4)], left_out)] == ["a", "we", "love", "you", "sister", "b"]
assert [x["w"] for x in unstretched([w("part", 20.0, 20.4)], left_out[:3])] == ["part"]      # too few to be a sentence
print("ok   no stuck captions")
