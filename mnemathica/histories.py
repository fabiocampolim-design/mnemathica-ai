"""WM-10 for a single proposition and one undated retrospective receipt.

Use the reference evaluator for both hypotheses. Only the authorized
caller can enable the additional comparison. Ordinary queries are unchanged.
"""

from dataclasses import dataclass
from typing import Literal

from . import Answer, Cosmos, Focus, Question, Runtime, Statement
from .model import reported
from .runtime import Path
from .uncertain import Assessment

Frequency = Literal["always", "sometimes", "never"]


@dataclass(frozen=True)
class AcrossHistories:
    baseline: Answer
    # Empty balances mean no comparison. For this profile, the first balance
    # assumes the message is pending and the second assumes it has arrived.
    balances: tuple[str, ...] = ()
    support: Frequency | None = None
    opposition: Frequency | None = None
    # None means unavailable. An empty tuple is a completed comparison in
    # which no single exact derivation was common to all alternatives.
    common_paths: tuple[Path, ...] | None = None

    @property
    def common_evidence(self) -> tuple[Statement, ...] | None:
        """Recover original projected records, never the hypothetical receipt."""
        if self.common_paths is None:
            return None
        used = {key for path in self.common_paths for key in path.sources}
        return tuple(row for row in self.baseline.history if row.key in used)


@reported(
    lambda result: (
        f"balance={result.baseline.balance} alternatives={len(result.balances)}"
        if result.balances
        else f"balance={result.baseline.balance}"
    )
)
def compare(
    runtime: Runtime,
    world: Cosmos,
    focus: Focus,
    question: Question,
    *,
    release_alternatives: bool = False,
) -> AcrossHistories:
    """Summarize evidence over the fully evaluated alternatives in this profile."""
    result = Assessment(runtime, release_alternatives).compare(world, focus, question)
    if not result.balances:
        return AcrossHistories(result.baseline)

    def frequency(side: str) -> Frequency:
        # A dispute contributes to both independent tests. "Sometimes"
        # describes the two possibilities and says nothing about probability.
        occurs = [balance in (side, "both") for balance in result.balances]
        if all(occurs):
            return "always"
        return "sometimes" if any(occurs) else "never"

    return AcrossHistories(
        result.baseline,
        result.balances,
        frequency("for"),
        frequency("against"),
        result.common,
    )
