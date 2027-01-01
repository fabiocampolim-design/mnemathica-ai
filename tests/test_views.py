"""Reader checks. Each example starts from invented evidence in memory."""

import io
import unittest
from contextlib import redirect_stderr
from inspect import signature

from mnemathica import Atom, Origin, Receipt, WorldModel, local


class Views(unittest.TestCase):
    def test_public_world_model_identity(self):
        # The class shown in the manual must also be the one callers receive
        # from the bulk loader and when opening a hypothetical branch.
        from mnemathica import World
        from mnemathica.world import WorldModel as Implementation

        self.assertIs(WorldModel, Implementation)
        self.assertEqual(WorldModel.__name__, "WorldModel")
        self.assertIs(World, WorldModel)
        model = WorldModel.from_events([])
        self.assertIs(type(model), WorldModel)
        self.assertIs(type(model.branch("alternative")), WorldModel)

    def setUp(self):
        self.w = WorldModel()
        self.dock = self.w.entity("dock", kind="place")
        self.question = self.dock.ask("open", single=True)

    def chain(self, first=None):
        # C hides B during ordinary proof search. We must still check B's
        # link to A when the reader asks for complete predecessor chains.
        self.w.relate(self.dock, "open", "yes", key="A", origin=first)
        self.w.correct("A", "no", key="B")
        self.w.correct("B", "maybe", key="C")

    def test_hidden_grandparent(self):
        self.chain(local(reader="other"))
        view = self.w.scratch_session(allow="snapshot")
        self.assertEqual(view.ask(self.question).one(), "maybe")
        strict = self.w.scratch_session(allow="snapshot", strict=True)
        answer = strict.ask(self.question)
        self.assertEqual(answer.balance, "incomplete")
        self.assertFalse(answer.evidence or answer.values or answer.paths)
        self.assertEqual([row.key for row in answer.history], ["B", "C"])
        self.assertIn("strict", answer.context.policy)

    def test_strict_checks_grants_and_relevant_rules_only(self):
        self.chain()
        link = Atom(subject=self.dock.ref, relation="open", value="maybe")
        self.w.relate(self.dock, "ask", "staff", key="rule", requires=(link,))
        self.w.relate(self.dock, "city", "Bay", key="map")
        view = self.w.view(allow={"B", "C", "rule", "map"}, strict=True, explain=False)
        self.assertEqual(view.lookup("dock", "ask"), {"status": "incomplete"})
        self.assertEqual(
            view.lookup("dock", "city"), {"status": "supported", "value": "Bay"}
        )
        self.assertFalse(view.ask(self.question).limits)
        full = self.w.view(allow="snapshot", strict=True)
        self.assertEqual(full.lookup("dock", "ask")["evidence"], ["C", "rule"])
        self.assertEqual(len(full.history(self.question).rows), 3)

    def test_receipt_archive_and_known_cutoffs(self):
        receipt = Receipt(
            reader="caller",
            source="log",
            day=1,
            latest=3,
            recorded=5,
            kind="reconstructed",
        )
        self.chain(
            Origin(
                author="caller",
                source="notice",
                issued=0,
                recorded=0,
                receipts=(receipt,),
            )
        )
        for known, archive, expected in [
            (2, 5, "incomplete"),
            (4, 4, "incomplete"),
            (3, 5, "supported"),
        ]:
            view = self.w.view(
                allow="snapshot", strict=True, day=1, known=known, archive=archive
            )
            self.assertEqual(view.lookup("dock", "open")["status"], expected)

    def test_literal_conflict_and_opposition(self):
        self.w.relate(self.dock, "open", "no", key="z")
        old = self.w.view(allow="snapshot")
        self.w.relate(self.dock, "open", "yes", key="a")
        self.assertEqual(
            old.lookup("dock", "open"),
            {"status": "supported", "value": "no", "evidence": ["z"]},
        )
        self.assertEqual(
            old.lookup("other", "open"), {"status": "unknown", "evidence": []}
        )
        self.assertEqual(old.lookup("dock", "absent"), old.lookup("other", "open"))
        self.w.relate(self.dock, "open", "no", key="n", side="-")
        self.assertEqual(
            self.w.view(allow={"n"}).lookup("dock", "open"),
            {"status": "opposed", "opposed": ["no"], "evidence": ["n"]},
        )
        self.assertEqual(
            self.w.view(allow={"n", "a"}).lookup("dock", "open")["status"], "mixed"
        )
        for keys in ({"z", "a"}, {"z", "n"}, {"z", "a", "n"}):
            result = self.w.view(allow=keys).lookup("dock", "open")
            self.assertEqual(result["status"], "conflict")
            self.assertEqual(result["evidence"], sorted(keys))
            self.assertNotIn("value", result)

    def test_identity_and_result_only(self):
        # A place named "dock" and the word "dock" must stay distinguishable.
        self.w.relate(self.dock, "next", self.dock, key="secret-id")
        result = self.w.view(allow="snapshot", explain=False)
        log = io.StringIO()
        with redirect_stderr(log):
            self.assertEqual(
                result.lookup("dock", "next"),
                {"status": "supported", "value": {"key": "dock", "kind": "place"}},
            )
            result._runtime.disclose = False  # Exercise the low-level refusal.
            for subject in ("dock", "absent"):
                self.assertEqual(result.lookup(subject, "next"), {"status": "withheld"})
        self.assertNotIn("secret-id", log.getvalue())

    def test_session_parameters_are_discoverable_and_checked(self):
        for method in (self.w.scratch_session, self.w.view):
            self.assertIn("allow", signature(method).parameters)
            with self.assertRaises(TypeError):
                method(allow="snapshot", strict="no")
            with self.assertRaises(TypeError):
                method()
