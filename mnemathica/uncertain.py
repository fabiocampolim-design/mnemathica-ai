"""Opt-in comparison of one unknown delivery in an authorized evidence view.

The ordinary Runtime and Answer stay unchanged. The trusted harness may
authorize a separate comparison, including its two conditional balances.
"""

from dataclasses import dataclass

from . import Answer, Receipt, Runtime
from .runtime import Path, evaluate


@dataclass(frozen=True)
class Comparison:
    baseline: Answer
    # Order matters. The first scenario excludes the receipt at the cutoff.
    # The second includes it. Neither one claims to be the actual history.
    balances: tuple[str, ...] = ()
    common: tuple[Path, ...] = ()


@dataclass(frozen=True)
class Assessment:
    runtime: Runtime
    release_alternatives: bool = False

    def compare(self, world, focus, question):
        rt = self.runtime
        # An outcome or refusal can reveal the existence of a hidden change.
        # Check before revealing even whether the extra question applies.
        if self.release_alternatives is not True or not rt.explain or not rt.disclose:
            return Comparison(Answer("withheld"))
        original = rt.query(world, focus, question)
        result = Comparison(original)
        if question.value is None or original.limits != ("unknown availability",):
            return result

        # Work on the already projected history. The reader, archive and all
        # grants remain fixed. Limit this trial to one undated receipt.
        unknown = [r for r in original.history if r.origin.receipts[0].day is None]
        if len(unknown) != 1:
            return result
        row = unknown[0]
        # This profile tests an undated retrospective receipt. Both sides
        # of the cutoff must be possible between issue and registration.
        if not row.origin.issued <= focus.known < row.origin.receipts[0].recorded:
            return result
        # A representative day is sufficient for this threshold-only query.
        # It is a local stipulation, never put into a world or an explanation.
        hypothetical = Receipt(
            reader=focus.reader,
            day=focus.known,
            recorded=row.origin.receipts[0].recorded,
            kind="stipulated",
            source="scenario only",
        )
        origin = row.origin._updated(receipts=(hypothetical,))
        assumed = row._updated(origin=origin)
        without = tuple(r for r in original.history if r.key != row.key)
        with_row = tuple(assumed if r.key == row.key else r for r in original.history)

        def scenario(history):
            # Both alternatives answer the very same question. Changing
            # assumptions as well would defeat this one-receipt comparison.
            return evaluate(history, question, rt.assumptions, True, focus.known)

        pending, received = scenario(without), scenario(with_row)
        if pending.limits or received.limits:
            return result
        # Compare complete derivations, including polarity, binding, sources
        # and assumptions. A matching balance alone proves no common route.
        common = tuple(path for path in pending.paths if path in received.paths)
        return Comparison(original, (pending.balance, received.balance), common)
