"""A public, deterministic acceptance panel. No model, grader or private inputs.

Each case has a hand-written expectation. Repeat it with reversed input
and renamed IDs, including links. Keep unrelated records in the history
so a lookup that scans just the subject or just the property will fail.
"""

import unittest
from itertools import product

from mnemathica import WorldModel, local


def report(key, value="yes", **fields):
    row = {"id": key, "subject": "north", "property": "available"}
    if value is not None:
        row["value"] = value
    return row | fields


# Revise a single issuer's statement. A reversal of the withdrawal can
# reinstate the correction. Independent reports retain their own identity.
A = report("a")
B = report("b", "no", kind="correction", target="a")
C = report("c", kind="correction", target="b")
D = report("d", None, kind="withdraw", target="b")
E = report("e", None, kind="withdraw", target="d")
F = report("f", "no", origin=local(day=2))
G = report("g", kind="instruction")
H = report("h", "no", kind="instruction", supersedes="g", start=3)
I = report("i", "no", kind="opposition")
J = report("j", start=1, stop=3)
LATE = dict(A, origin=local(readers={"caller": 4}))
HIDDEN = dict(A, origin=local(reader="someone-else"))

# The first distractor has the requested property on another object.
# The second has the requested subject with a different property.
DISTRACTORS = [
    report("x", "other", subject="south"),
    report("y", "other", property="capacity"),
]

# Each expected tuple contains the compact status, sole value (if any)
# and the complete set of proof IDs. No expected answer enters the loader.
CASES = [
    ("silence", [], {}, ("unknown", None, "")),
    ("positive", [A], {}, ("supported", "yes", "a")),
    ("literal no", [F], {}, ("supported", "no", "f")),
    ("agreement", [A, report("k")], {}, ("supported", "yes", "ak")),
    ("disagreement", [A, F], {}, ("conflict", None, "af")),
    ("opposition", [I], {}, ("opposed", None, "i")),
    ("denial", [I, F], {}, ("conflict", None, "fi")),
    ("different values", [A, I], {}, ("mixed", None, "ai")),
    ("revised", [A, B], {}, ("supported", "no", "b")),
    ("twice", [A, B, C], {}, ("supported", "yes", "c")),
    ("retracted", [A, B, D], {}, ("supported", "yes", "a")),
    ("restored", [A, B, D, E], {}, ("supported", "no", "b")),
    ("first instruction", [G, H], {"day": 2}, ("supported", "yes", "g")),
    ("replacement", [G, H], {}, ("supported", "no", "h")),
    ("start", [J], {"day": 1}, ("supported", "yes", "j")),
    ("stop", [J], {}, ("unknown", None, "")),
    ("late delivery", [LATE], {}, ("unknown", None, "")),
    ("later knowledge", [LATE], {"known": 4}, ("supported", "yes", "a")),
    ("old archive", [LATE], {"known": 4, "archive": 3}, ("unknown", None, "")),
    ("hidden target", [HIDDEN, B], {}, ("incomplete", None, "")),
    ("hidden ancestor", [HIDDEN, B, C], {}, ("incomplete", None, "")),
    ("hidden beneath withdrawal", [HIDDEN, B, D], {}, ("incomplete", None, "")),
    (
        "missing command",
        [dict(G, origin=local(reader="else")), H],
        {},
        ("incomplete", None, ""),
    ),
    ("independent arrival", [A, B, F], {}, ("supported", "no", "bf")),
]


def remap(row, names):
    # Identity changes must travel through *both* kinds of predecessor link.
    return {
        k: names[v] if k in ("id", "target", "supersedes") else v
        for k, v in row.items()
    }


class Replay(unittest.TestCase):
    def test_public_panel(self):
        self.assertEqual(len(CASES), 24)
        for (name, rows, filters, expected), reverse, relabel in product(
            CASES, (False, True), (False, True)
        ):
            with self.subTest(name=name, reverse=reverse, relabel=relabel):
                history = rows + DISTRACTORS
                # Relabel before reversing to vary these factors independently.
                names = {
                    r["id"]: ("revision-" + str(99 - i) if relabel else r["id"])
                    for i, r in enumerate(history)
                }
                inputs = [remap(r, names) for r in history]
                if reverse:
                    inputs.reverse()
                world = WorldModel.from_events(inputs)
                view = world.view(
                    allow="snapshot", strict=True, **({"day": 3} | filters)
                )
                result = view.lookup("north", "available")
                status, value, ids = expected
                self.assertEqual(result["status"], status)
                self.assertEqual(result.get("value"), value)
                self.assertEqual(result["evidence"], sorted(names[key] for key in ids))
