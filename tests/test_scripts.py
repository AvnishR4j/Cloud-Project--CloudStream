"""Pure logic in the operator scripts."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from tune_thresholds import cosine, propose  # noqa: E402


def test_cutoffs_sit_above_the_class_and_catch_copies():
    rng = random.Random(4)
    base = [rng.gauss(0, 1) for _ in range(256)]
    vecs = {f"s{i}": [b + rng.gauss(0, 0.55) for b in base] for i in range(24)}
    vecs["s5"] = [x + rng.gauss(0, 0.12) for x in vecs["s4"]]
    vecs["s7"] = [x + rng.gauss(0, 0.35) for x in vecs["s6"]]
    ids = sorted(vecs)
    pairs = {(a, b): cosine(vecs[a], vecs[b]) for i, a in enumerate(ids) for b in ids[i + 1:]}
    review, flag, stats = propose(list(pairs.values()))
    assert stats["median"] < review < flag <= 0.99
    assert pairs[("s4", "s5")] >= flag
    assert pairs[("s6", "s7")] >= review
    honest = [s for (a, b), s in pairs.items() if {a, b} not in ({"s4", "s5"}, {"s6", "s7"})]
    assert sum(s >= review for s in honest) <= 1


def test_cutoffs_never_drop_below_the_floor():
    review, flag, _ = propose([0.1, 0.12, 0.11, 0.13, 0.1, 0.12])
    assert review == 0.80 and flag == 0.84
