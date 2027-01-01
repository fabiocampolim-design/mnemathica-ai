"""Optional checks for a reviewer who can read the underlying explanations.

These helpers use one Session throughout. They never inspect the author's
world, broaden a grant, resolve a dispute or change the answer being reviewed.
"""

from collections import Counter
from dataclasses import dataclass

from . import Question, Ref
from .interactive import Reading, Session, Table, label
from .model import reported


@dataclass(frozen=True)
class Review:
    table: Table
    disputes: tuple[Reading, ...]  # D1, D2, ... in the table, each with its own paths.


@reported(lambda result: f"disputes={len(result.disputes)}")
def review(view: Session, answer: Reading, *, single=()) -> Review:
    """Place excerpts beside interpretations and flag disputed premises.

    Supply the relation names for which different positive values compete.
    Otherwise only opposition to the exact required value counts as a dispute.
    """
    explanation = view.explain(answer)  # Check grant and issuing session first.
    if isinstance(single, str):
        raise TypeError("Use a collection of relation names")
    unique = frozenset(single)
    checked = {}
    disputes = []
    rows = []
    # Each path includes nested rules. Check the premises of each rule once,
    # even when the same rule participates in several paths.
    for row in answer.evidence:
        flags = []
        for term in row.requires:
            query = Question(
                subject=term.subject,
                relation=term.relation,
                single=term.relation in unique,
                value=None if term.relation in unique else term.value,
            )
            if query not in checked:
                result = view.ask(query)
                if result.balance == "both":
                    disputes.append(result)
                    checked[query] = f"D{len(disputes)}"
                else:
                    checked[query] = ""
            if checked[query]:
                flags.append(f"{checked[query]} {term.subject.key}.{term.relation}")
        atom = row.atom
        rows.append(
            (
                row.key,
                f"{row.side} {atom.subject.key}.{atom.relation} → {label(atom.value)}",
                ", ".join(flags) or "—",
                row.origin.source,
                row.origin.quote or "—",
            )
        )
    columns = ("Record", "Claim", "Disputed premise", "Source", "Excerpt")
    return Review(Table(explanation.title, columns, tuple(rows)), tuple(disputes))


@dataclass(frozen=True)
class Tally:
    counts: dict[Ref | str, int]
    unresolved: dict[Ref, str]
    answers: dict[Ref, Reading]


def tally_status(result):
    status = (
        f"members={len(result.answers)} counted={sum(result.counts.values())} "
        f"pending={len(result.unresolved)}"
    )
    for reason, count in Counter(result.unresolved.values()).items():
        status += f" {reason}={count}"
    return status


@reported(tally_status)
def tally(view: Session, items, relation: str) -> Tally:
    """Recompute one field for a declared roster. Preserve every member's evidence.

    Count only single, unopposed values. Never infer a field from silence or
    replace a historical total. Review derived fields separately for disputes.
    """
    counts = Counter()
    unresolved = {}
    answers = {}
    for item in items:
        if item.ref in answers:
            raise ValueError("Duplicate roster member")
        answer = view.ask(item.ask(relation, single=True))
        if answer.context is None:
            raise PermissionError("An auditable tally requires explanations")
        answers[item.ref] = answer
        # The single-valued question already turned competing alternatives
        # into a dispute. A sole value supported twice still counts once.
        if answer.balance == "for":
            counts[answer.one()] += 1
        else:
            unresolved[item.ref] = answer.balance
    if not answers:
        raise ValueError("Supply a nonempty roster")
    return Tally(dict(counts), unresolved, answers)
