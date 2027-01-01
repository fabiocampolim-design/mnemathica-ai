"""Construction, evidence selection and reconstruction with synthetic inputs."""

import io
import unittest
from contextlib import redirect_stderr
from copy import deepcopy
from itertools import permutations

from mnemathica import EventError, WorldModel, local


def event(key, value="yes", **fields):
    # Every example can be read independently of the other test methods.
    row = {"id": key, "subject": "dock", "property": "open", **fields}
    if value is not None:
        row["value"] = value
    return row


A = event("A")
B = event("B", "no", kind="correction", target="A")
C = event("C", "maybe", kind="correction", target="B")
W = event("W", None, kind="withdraw", target="B")


def query(rows, **options):
    view = WorldModel.from_events(rows).view(allow="snapshot", **options)
    return view.lookup("dock", "open")


class Events(unittest.TestCase):
    def test_permutations_and_repeat_loads(self):
        for rows in permutations((A, B, C)):
            world = WorldModel.from_events(iter(rows))
            self.assertEqual(len(world.cosmos.refs), 1)
            self.assertEqual(list(world.cosmos.statements), ["A", "B", "C"])
            self.assertEqual(
                world.view(allow="snapshot").lookup("dock", "open"),
                {"status": "supported", "value": "maybe", "evidence": ["C"]},
            )
            self.assertIsNot(world["dock"], WorldModel.from_events(rows)["dock"])

    def test_explicit_identity_and_branch(self):
        w = WorldModel()
        east = w.get_or_create("Depot", key="east", kind="site")
        self.assertIs(east, w.get_or_create("Depot", key="east", kind="site"))
        west = w.get_or_create("Depot", key="west", kind="site")
        self.assertNotEqual(east.ref, west.ref)
        for name, kind in (("Depot", "firm"), ("Depot 2", "site")):
            with self.assertRaises(ValueError):
                w.get_or_create(name, key="east", kind=kind)
        # The same nickname on a branch must never write into the parent.
        child = w.branch("later")
        self.assertIsNot(child.get_or_create("Depot", key="east", kind="site"), east)
        with self.assertRaises(ValueError):
            w.entity("Depot", key="east", kind="site")

    def test_withdraw_and_restore_with_separate_intervals(self):
        cancel = dict(W, start=2, stop=5)
        undo = event("U", None, kind="withdraw", target="W", start=3, stop=4)
        for day, key in enumerate(["B", "B", "A", "B", "A", "B"]):
            self.assertEqual(query([undo, cancel, B, A], day=day)["evidence"], [key])
        world = WorldModel.from_events([dict(A, start=1, stop=4)])
        first = world.withdraw("A", key="one")
        second = world.withdraw("one", key="two", stop=None)
        self.assertEqual((first.start, first.stop), (1, 4))
        self.assertEqual(
            (second.start, second.stop, second.atom.value), (1, None, "yes")
        )
        self.assertEqual(query([event("R", "withdraw")])["value"], "withdraw")

    def test_origins_readers_and_three_cutoffs(self):
        origin = local(
            author="team", source="report@v2", day=1, readers={"May": 2, "Joe": 5}
        ).model_dump(mode="json")
        # The receipt can arrive before its entry in the archive.
        origin["receipts"][0]["recorded"] = 4
        rows = [dict(A, origin=origin, start=2, stop=5)]
        before = deepcopy(rows)
        for day, known, archive, expected in [
            (2, 2, 4, "supported"),
            (2, 1, 4, "unknown"),
            (2, 2, 3, "unknown"),
            (1, 2, 4, "unknown"),
            (5, 5, 5, "unknown"),
        ]:
            self.assertEqual(
                query(rows, reader="May", day=day, known=known, archive=archive)[
                    "status"
                ],
                expected,
            )
        world = WorldModel.from_events(rows)
        visible = world.view(allow="snapshot", reader="May", day=4)
        proof = visible.ask(world["dock"].ask("open")).evidence[0]
        self.assertEqual(proof.origin.source, "report@v2")
        self.assertEqual([r.reader for r in proof.origin.receipts], ["May"])
        self.assertEqual(rows, before)

    def test_instructions_do_not_win_by_timestamp(self):
        first = dict(A, kind="instruction")
        change = event("D", "no", kind="instruction", origin=local(day=2))
        self.assertEqual(query([change, first], day=2)["status"], "conflict")
        change["supersedes"] = "A"
        self.assertEqual(query([change, first], day=1)["evidence"], ["A"])
        self.assertEqual(query([change, first], day=2)["evidence"], ["D"])
        self.assertEqual(
            query([change, dict(first, origin=local(reader="other"))], day=2)["status"],
            "incomplete",
        )

    def test_no_class_inference_and_exact_id_order(self):
        rows = [
            event("x2"),
            event("x10"),
            event("else", "no", subject="place"),
            event("class", "place", property="is_a"),
        ]
        self.assertEqual(query(rows)["evidence"], ["x10", "x2"])
        self.assertEqual(query([]), {"status": "unknown", "evidence": []})
        self.assertEqual(query([dict(A, kind="opposition"), B])["opposed"], ["no"])

    def test_rejected_links_and_bad_dates(self):
        order = dict(A, kind="instruction")
        for rows, code in [
            ([A, A], "duplicate"),
            ([B], "missing_target"),
            ([A, dict(B, subject="west")], "cross_slot"),
            ([A, dict(B, property="closed")], "cross_slot"),
            ([dict(B, target="C"), C], "cycle"),
            ([order, B], "wrong_kind"),
            ([A, dict(B, kind="instruction")], "wrong_link"),
            (
                [A, dict(B, kind="instruction", target=None, supersedes="A")],
                "wrong_kind",
            ),
            ([A, dict(B, origin=local(author="another"))], "issuer"),
            ([dict(A, origin=local(day=1)), B], "chronology"),
            ([A, dict(B, start=3)], "scope"),
            ([dict(A, stop=1), dict(B, stop=None)], "scope"),
            ([A, B, dict(W, value="yes")], "literal"),
            ([A, B, dict(W, stop=0)], "interval"),
            ([dict(A, stop=0)], "interval"),
            ([dict(A, start=True)], "int_type"),
            ([dict(A, origin=None)], "missing"),
            ([dict(order, stop=1)], "unsupported"),
            ([event("D", None)], "missing"),
            ([dict(order, origin=local(day=2), start=1)], "chronology"),
            ([dict(A, id=" ")], "string_pattern_mismatch"),
            ([dict(A, kind="odd")], "literal_error"),
            ([object()], "object"),
        ]:
            with self.subTest(code=code), self.assertRaises(EventError) as error:
                WorldModel.from_events(rows)
            self.assertEqual(error.exception.code, code)

    def test_error_location_and_no_data_in_diagnostics(self):
        origin = local(source="private").model_dump(mode="json")
        origin["receipts"][0]["day"] = "private"
        for row, field in [
            (dict(A, origin=origin), "origin.receipts.0.day"),
            (dict(A, private="private"), "unexpected"),
        ]:
            log = io.StringIO()
            with redirect_stderr(log), self.assertRaises(EventError) as error:
                WorldModel.from_events([event("private"), row])
            self.assertEqual((error.exception.index, error.exception.field), (1, field))
            self.assertNotIn("private", str(error.exception) + log.getvalue())
            self.assertIn("failed EventError", log.getvalue())
