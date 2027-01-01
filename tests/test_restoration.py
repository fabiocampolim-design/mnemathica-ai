"""Public checks for the composition of corrections and withdrawals.

These invented records are enough to exercise the product on its own.
The tests need neither an external evaluator nor a saved reader state.
"""

import unittest
from itertools import permutations, product

from mnemathica import Atom, WorldModel, local

QUESTION = {"reader": "Jo", "day": 5, "known": 5, "archive": 5}


def event(key, day, value=None, *, target=None, **overrides):
    """One edition per day, with a separately identifiable delivery record."""
    row = {
        "id": key,
        "subject": "train",
        "property": "route",
        "kind": "fact" if target is None else "correction",
        "origin": {
            "author": "desk",
            "source": key,
            "issued": day,
            "recorded": day,
            "receipts": [{"reader": "Jo", "day": day, "recorded": day, "source": key}],
        },
    }
    if target is not None:
        row["target"] = target
    if value is None:
        row["kind"] = "withdraw"
    else:
        row["value"] = value
    return row | overrides


def notices():
    """Use a fresh list so a change of audience or date stays in its test."""
    return [
        event("a", 0, "direct"),
        event("b", 1, "express", target="a"),
        event("c", 2, "local", target="b"),
        event("d", 3, target="c"),
        event("e", 4, target="d"),
    ]


def read(world, **options):
    return world.view(**({"allow": "snapshot"} | QUESTION | options))


def route(world, **options):
    return read(world, **options).lookup("train", "route")


def supported(value, *keys):
    return {"status": "supported", "value": value, "evidence": sorted(keys)}


class Restoration(unittest.TestCase):
    def test_every_order_of_the_three_stages(self):
        # A genuine conflict or even one stale evidence ID fails this check.
        # The first two stages are controls for the restored third stage.
        for size, expected, count in [
            (3, supported("local", "c"), 6),
            (4, supported("express", "b"), 24),
            (5, supported("local", "c"), 120),
        ]:
            seen = 0
            for order in permutations(notices()[:size]):
                world = WorldModel.from_events(order)
                for mode in ({}, {"strict": True}):
                    self.assertEqual(route(world, **mode), expected)
                seen += 1
            self.assertEqual(seen, count)

    def test_incremental_history_snapshots_and_provenance(self):
        # Bypass the bulk loader. A view opened before the next change must
        # continue to answer from the version its original reader saw.
        w = WorldModel()
        train = w.get_or_create("train")
        question = train.ask("route", single=True)
        snapshots = []
        for day, (key, value, target) in enumerate(
            [
                ("a", "direct", None),
                ("b", "express", "a"),
                ("c", "local", "b"),
                ("d", None, "c"),
                ("e", None, "d"),
            ]
        ):
            source = local("desk", f"board@{day}", day=day, reader="Jo")
            if target is None:
                w.relate(train, "route", value, key=key, origin=source)
            elif value is None:
                w.withdraw(target, key=key, origin=source)
            else:
                w.correct(target, value, key=key, origin=source)
            snapshots.append(read(w, strict=True))

        for day, (key, literal) in enumerate(
            [
                ("a", "direct"),
                ("b", "express"),
                ("c", "local"),
                ("b", "express"),
                ("c", "local"),
            ]
        ):
            expected = supported(literal, key)
            self.assertEqual(snapshots[day].lookup("train", "route"), expected)
            # The same state must be reconstructible from the longer log.
            self.assertEqual(route(w, day=day, known=day, archive=day), expected)

        original = snapshots[2].ask(question)
        restored = snapshots[4].ask(question)
        self.assertEqual(restored.paths, original.paths)
        self.assertEqual(restored.evidence, original.evidence)
        self.assertEqual(restored.evidence[0].origin.source, "board@2")
        self.assertEqual([r.key for r in restored.history], list("abcde"))
        self.assertEqual(
            [r.target for r in restored.history], [None, "a", "b", "c", "d"]
        )
        self.assertEqual(snapshots[3].history(question).withdrawn, {"c"})
        table = snapshots[4].history(question)
        self.assertEqual(table.withdrawn, {"d"})
        self.assertEqual(
            table.proof_numbers, {"a": (), "b": (), "c": (1,), "d": (), "e": ()}
        )
        self.assertEqual(
            route(w, explain=False), {"status": "supported", "value": "local"}
        )

    def test_bounded_linear_chains_and_nested_withdrawals(self):
        # Independent expectation: the visible value is the last edition.
        # One withdrawal reveals the preceding edition, two undo each other.
        # No lower-level mechanism from the product computes this oracle.
        for length in range(1, 9):
            rows = []
            for index in range(length):
                key = f"notice-{index}"
                prior = rows[-1]["id"] if rows else None
                rows.append(event(key, index, f"version-{index}", target=prior))
            answers = []
            for depth in range(11):
                if depth:
                    rows.append(
                        event(
                            f"undo-{depth}", length + depth - 1, target=rows[-1]["id"]
                        )
                    )
                world = WorldModel.from_events(reversed(rows))
                winner = length - 1 - depth % 2
                if winner < 0:
                    expected = {"status": "unknown", "evidence": []}
                else:
                    expected = supported(f"version-{winner}", f"notice-{winner}")
                for strict in (False, True):
                    actual = route(world, day=20, known=20, archive=20, strict=strict)
                    self.assertEqual(actual, expected, (length, depth, strict))
                # Removing the effect of the previous withdrawal restores
                # the entire compact answer from two steps ago.
                if depth >= 2:
                    self.assertEqual(actual, answers[-2])
                answers.append(actual)

    def test_all_withdrawal_trees_up_to_five_edits(self):
        # Each new withdrawal can target the tip or any previous withdrawal.
        # Evaluate each tree independently, from the target toward its
        # children. One surviving child suffices to cancel its parent.
        def survives(key, children):
            return not any(survives(child, children) for child in children[key])

        checked = 0
        for count in range(6):
            for targets in product(*(range(i) for i in range(1, count + 1))):
                rows = notices()[:3]
                keys = ["c"] + [f"w{i}" for i in range(count)]
                children = {key: [] for key in keys}
                for i, parent in enumerate(targets, start=1):
                    children[keys[parent]].append(keys[i])
                    rows.append(event(keys[i], 2 + i, target=keys[parent]))
                expected = (
                    supported("local", "c")
                    if survives("c", children)
                    else supported("express", "b")
                )
                canceled = {key for key in keys if not survives(key, children)}
                w = WorldModel.from_events(rows)
                q = w["train"].ask("route", single=True)
                for strict in (False, True):
                    v = read(w, day=9, known=9, archive=9, strict=strict)
                    self.assertEqual(v.lookup("train", "route"), expected, targets)
                    self.assertEqual(v.history(q).withdrawn, canceled, targets)
                checked += 1
        # 0! + 1! + ... + 5! covers 154 distinct labeled histories.
        self.assertEqual(checked, 154)

    def test_earlier_editions_of_a_long_chain(self):
        # Several separate withdrawals remove a suffix one edition at a
        # time. Canceling the last change must return to the previous tip.
        rows = notices()[:3] + [
            event("p", 3, "coastal", target="c"),
            event("q", 4, "scenic", target="p"),
            event("r", 5, target="q"),
            event("s", 6, target="p"),
            event("t", 7, target="s"),
            event("u", 8, target="r"),
        ]
        w = WorldModel.from_events(reversed(rows))
        for day, key, value in [
            (4, "q", "scenic"),
            (5, "p", "coastal"),
            (6, "c", "local"),
            (7, "p", "coastal"),
            (8, "q", "scenic"),
        ]:
            for strict in (False, True):
                self.assertEqual(
                    route(w, known=day, archive=9, strict=strict), supported(value, key)
                )

    def test_independent_witnesses_and_downstream_rules(self):
        # Even an independent witness repeating the very first value
        # cannot turn that superseded notice into an additional proof.
        rows = notices()
        rows.append(event("x", 0, "local", origin=local("station", "map", reader="Jo")))
        w = WorldModel.from_events(rows)
        self.assertEqual(route(w), supported("local", "c", "x"))
        train = w["train"]
        for key, value in [("old", "direct"), ("current", "local")]:
            premise = Atom(subject=train.ref, relation="route", value=value)
            w.relate(
                train,
                "connection",
                key,
                key=key,
                requires=(premise,),
                origin=local(reader="Jo"),
            )
        result = read(w).lookup("train", "connection")
        self.assertEqual(result, supported("current", "c", "current", "x"))
        w.relate(
            train, "route", "direct", key="y", origin=local("crew", "call", reader="Jo")
        )
        result = route(w, strict=True)
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(set(result["values"]), {"direct", "local"})
        self.assertEqual(result["evidence"], ["c", "x", "y"])

    def test_reader_projection_and_missing_links(self):
        rows = notices()
        for i, row in enumerate(rows):
            # Jo sees the whole sequence. Max lacks the cancellation,
            # Lou lacks both withdrawals and Sam missed the original.
            audience = ["Jo"]
            if i < 4:
                audience.append("Max")
            if i < 3:
                audience.append("Lou")
            if i > 0:
                audience.append("Sam")
            row["origin"] = local("desk", row["id"], day=i, readers=audience)
        w = WorldModel.from_events(rows)
        for reader, key, value, visible in [
            ("Jo", "c", "local", "abcde"),
            ("Max", "b", "express", "abcd"),
            ("Lou", "c", "local", "abc"),
        ]:
            v = read(w, reader=reader, strict=True)
            self.assertEqual(v.lookup("train", "route"), supported(value, key))
            answer = v.ask(w["train"].ask("route", single=True))
            self.assertEqual([r.key for r in answer.history], list(visible))
            for row in answer.history:
                self.assertEqual([r.reader for r in row.origin.receipts], [reader])

        # Strict checks every selected link. Compatibility still allows a
        # suppressed row to hide its own missing target, as in alpha 1.
        incomplete = {"status": "incomplete", "evidence": []}
        for options, ordinary in [
            ({"reader": "Sam"}, supported("local", "c")),
            ({"allow": set("bcde")}, supported("local", "c")),
            ({"allow": set("abde")}, supported("express", "b")),
            ({"allow": set("acde")}, incomplete),
            ({"allow": set("abce")}, incomplete),
        ]:
            self.assertEqual(route(w, **options), ordinary)
            self.assertEqual(route(w, strict=True, **options), incomplete)
            self.assertEqual(
                route(w, strict=True, explain=False, **options),
                {"status": "incomplete"},
            )

    def test_validity_knowledge_and_archival_cutoffs(self):
        rows = notices()
        # The withdrawal outlasts the cancellation. The last receipt is
        # logged on day 9, three days after delivery and after expiry.
        rows[3].update(start=2, stop=8)
        rows[4].update(start=4, stop=7)
        rows[4]["origin"]["recorded"] = 5
        rows[4]["origin"]["receipts"][0].update(day=6, recorded=9)
        w = WorldModel.from_events(rows)
        for day, known, archive, tip in [
            (1, 9, 9, "c"),
            (2, 9, 9, "b"),
            (3, 9, 9, "b"),
            (4, 5, 9, "b"),
            (4, 6, 8, "b"),
            (4, 6, 9, "c"),
            (6, 9, 9, "c"),
            (7, 9, 9, "b"),
            (8, 9, 9, "c"),
        ]:
            expected = (
                supported("local", "c") if tip == "c" else supported("express", "b")
            )
            for strict in (False, True):
                self.assertEqual(
                    route(w, day=day, known=known, archive=archive, strict=strict),
                    expected,
                    (day, known, archive),
                )

        # A late report entry independently gates the same receipt.
        rows[4]["origin"]["recorded"] = 10
        late = WorldModel.from_events(rows)
        self.assertEqual(route(late, known=6, archive=9), supported("express", "b"))
        self.assertEqual(route(late, known=6, archive=10), supported("local", "c"))

    def test_uncertain_delivery_and_strict_review(self):
        rows = notices()
        receipt = rows[-1]["origin"]["receipts"][0]
        receipt.update(kind="reconstructed", latest=7, recorded=8)
        w = WorldModel.from_events(rows)
        for strict in (False, True):
            v = read(w, known=6, archive=8, strict=strict)
            question = w["train"].ask("route", single=True)
            self.assertEqual(
                v.lookup("train", "route"), {"status": "incomplete", "evidence": []}
            )
            self.assertIsNone(v.history(question).withdrawn)
            self.assertEqual(
                route(w, known=7, archive=8, strict=strict), supported("local", "c")
            )

    def test_opposition_and_assumptions_survive_restoration(self):
        w = WorldModel()
        item = w.get_or_create("train")
        w.relate(item, "route", "direct", side="-", key="a", assumptions=("weekday",))
        w.correct("a", "express", key="b")
        w.correct("b", "local", key="c")
        w.withdraw("c", key="d")
        w.withdraw("d", key="e")
        self.assertEqual(
            route(w, reader="caller"), {"status": "unknown", "evidence": []}
        )
        result = route(w, reader="caller", assumptions=("weekday",))
        self.assertEqual(
            result, {"status": "opposed", "opposed": ["local"], "evidence": ["c"]}
        )

    def test_forks_and_instruction_replacements_keep_their_own_rules(self):
        # Canceling a withdrawal introduces no authority to resolve a fork.
        fork = event("other", 3, "coastal", target="b")
        original = WorldModel.from_events(notices()[:3] + [fork])
        restored = WorldModel.from_events(notices() + [fork])
        self.assertEqual(route(restored), route(original))
        self.assertEqual(route(restored)["status"], "conflict")

        # A separate explicit instruction chain in the same session must
        # retain its supersession links and its own predecessor checks.
        w = WorldModel.from_events(notices())
        train = w["train"]
        for name, prior in [("wait", None), ("board", "wait"), ("leave", "board")]:
            w.instruct(
                train,
                "order",
                name,
                key=name,
                supersedes=prior,
                origin=local("desk", "orders", reader="Jo"),
            )
        for strict in (False, True):
            v = read(w, strict=strict)
            self.assertEqual(v.lookup("train", "order"), supported("leave", "leave"))
            self.assertEqual(v.lookup("train", "route"), supported("local", "c"))
            limited = read(w, strict=strict, allow={"board", "leave"})
            self.assertEqual(limited.lookup("train", "order")["status"], "incomplete")
        with self.assertRaises(ValueError):
            w.withdraw("leave", key="invalid", origin=local("desk", reader="Jo"))
