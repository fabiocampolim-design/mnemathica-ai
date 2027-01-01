"""Current in-memory WorldModel. The earlier interactive API remains reproducible.

WM-11 applies to the evidence visible in one fixed reader session. Keep
the original records for history and use a separate projection for proof.
WM-12 reviews each proof within that session, leaving the answer intact.
WM-13 uses those reviews for a separate count over an explicit roster.
WM-14 connects the selected history to this answer's numbered proofs.
WM-15 retires explicitly replaced instructions in the same reader projection.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from copy import copy
from dataclasses import dataclass, replace
from typing import Self

from . import Question, Ref, local
from .events import load
from .interactive import Reading, Session, Table, label
from .interactive import World as OriginalWorld
from .model import _UNSET, Entity, Instruction, Origin, Statement, reported
from .review import Tally, tally, tally_status
from .runtime import answer_status, available, slot


def _dependent_slots(rows, gaps):
    """A visible rule cannot turn a missing prerequisite into a firm answer."""
    # A set grows until every reachable conclusion has been visited. This
    # also terminates for cyclic rules. Proof search handles cycles separately.
    while gaps:
        more = {slot(r.atom) for r in rows if any(slot(p) in gaps for p in r.requires)}
        if more <= gaps:
            break
        gaps.update(more)
    return gaps


def _factual_gaps(rows, known):
    """Check every selected factual link *before* suppressing older versions."""
    by_key = {row.key: row for row in rows}
    gaps = set()
    for row in rows:
        if row.target is None:
            continue
        # Look only in this projection. A late, ungranted or missing record
        # has the same consequence. Never say which of these happened.
        prior = by_key.get(row.target)
        if prior is None:
            gaps.add(slot(row.atom))
            continue
        receipt = prior.origin.receipts[0]
        if receipt.day is None or (
            receipt.latest is not None and known < receipt.latest
        ):
            gaps.add(slot(row.atom))
    return _dependent_slots(rows, gaps)


def _instructions(rows, known):
    """Follow explicit links in the reader's view. Never break ties by order."""
    orders = {r.key: r for r in rows if isinstance(r, Instruction)}
    retired = set()
    gaps = set()
    for row in orders.values():
        if row.supersedes is None:
            continue
        prior = orders.get(row.supersedes)
        if prior is None:
            gaps.add(slot(row.atom))
            continue
        # Keep uncertain receipts in the projection so the evaluator still
        # reports incomplete knowledge, even in the middle of a chain.
        receipt = prior.origin.receipts[0]
        if receipt.day is not None and (
            receipt.latest is None or receipt.latest <= known
        ):
            retired.add(prior.key)

    # A missing link also prevents a downstream rule from quietly using
    # the partial history. Match the evaluator's visible dependency closure
    # even for readers that cannot receive the underlying explanations.
    return retired, _dependent_slots(rows, gaps)


def _certain(row, known):
    """The projected receipt must establish delivery by the knowledge cutoff."""
    receipt = row.origin.receipts[0]
    return receipt.day is not None and (
        receipt.latest is None or receipt.latest <= known
    )


def _withdrawn(rows, known):
    """Find targets of effective withdrawals in this reader's visible history."""
    # Every target was inserted before its dependents. Walk back along those
    # links so a cancellation can disable a withdrawal before it takes effect.
    # Two withdrawals can address the same target. Canceling just one of them
    # leaves the other in force, which simple odd/even counting would miss.
    suppressed = set()
    withdrawn = set()
    for row in reversed(rows):
        if row.target is None or row.key in suppressed or not _certain(row, known):
            continue
        suppressed.add(row.target)
        if row.side == "withdraw":
            withdrawn.add(row.target)
    return frozenset(withdrawn)


def _corrections(rows, known):
    """Find complete linear chains of direct corrections in the reader's view."""
    # A withdrawal changes which edition can contribute. It does not add a
    # new edition. In particular, a canceled withdrawal must leave the same
    # correction chain as if neither the withdrawal nor its undo had arrived.
    withdrawn = _withdrawn(rows, known)
    successors = defaultdict(list)
    for row in rows:
        if row.target is not None and row.side != "withdraw":
            successors[row.target].append(row)

    # Targets have already been validated by Cosmos. Start only at an
    # original assertion. An orphaned suffix cannot stand in for a chain.
    retired = set()
    latest = set()
    for first in rows:
        if first.target is not None or first.key not in successors:
            continue
        chain = []
        current = first
        while True:
            if not _certain(current, known):
                break
            if (
                current.requires
                or current.side == "withdraw"
                or current.side != first.side
                or current.start != first.start
                or current.stop != first.stop
                or set(current.assumptions) != set(first.assumptions)
            ):
                break
            chain.append(current.key)
            following = successors.get(current.key, ())
            if not following:
                # Find the surviving end of a complete chain. Keep withdrawn
                # editions and their cancellations in the evaluator's input:
                # it still checks missing links and uncertain availability.
                # An active withdrawal *inside* the surviving chain leaves a
                # break. Never join the two sides or pick between branches.
                while chain and chain[-1] in withdrawn:
                    chain.pop()
                if len(chain) >= 3 and withdrawn.isdisjoint(chain):
                    retired.update(chain[:-1])
                    latest.add(chain[-1])
                break
            if len(following) != 1:
                break  # No policy for choosing between competing edits.
            current = following[0]
    return retired, latest


@dataclass(frozen=True, repr=False)
class History(Table):
    """One entry per selected record. Both indexes are unknown for incomplete answers."""

    proof_numbers: dict[str, tuple[int, ...]] | None
    withdrawn: frozenset[str] | None


def _history_term(term):
    """A reference to a named entity can differ from a literal with that name."""
    field = f"{term.subject.key}.{term.relation}"
    if term.value is None:
        return field
    value = term.value
    if isinstance(value, Ref):
        value = f"{value.key} ({value.kind})"
    return f"{field} → {value}"


def _history_indexes(answer):
    if answer.balance == "incomplete":
        return None, None  # No paths were released. Even apparent non-use is uncertain.
    uses = {row.key: [] for row in answer.history}
    for number, path in enumerate(answer.paths, 1):
        for key in path.sources:
            uses[key].append(number)

    # Use the same cancellation rule on the original, authorized versions.
    # Only actual withdrawals earn that label. A replaced edition is unused.
    withdrawn = _withdrawn(answer.history, answer.context.focus.known)
    return {key: tuple(ids) for key, ids in uses.items()}, withdrawn


def _contribution(row, paths, numbers, withdrawn):
    if numbers is None:
        return "Unknown"
    if ids := numbers[row.key]:
        prefix = "Path " if len(ids) == 1 else "Paths "
        return prefix + ", ".join(f"{i} {paths[i - 1].side}" for i in ids)
    if row.key in withdrawn:
        return "Withdrawn"
    if row.side == "withdraw":
        return "Withdrawal (no proof)"
    return "Unused in this answer"


@dataclass(frozen=True, repr=False)
class Explanation(Table):
    """D1 is disputes[0]. Each path has its own tuple of dispute labels."""

    disputes: tuple[Reading, ...]
    path_disputes: tuple[tuple[str, ...], ...]
    incomplete_paths: tuple[int, ...]  # One-based path numbers as printed.


@dataclass(frozen=True)
class ReviewedTally(Tally):
    """Keep all proofs, including warnings on alternatives that did not qualify."""

    reviews: dict[Ref, Explanation]
    qualifying_paths: dict[Ref, tuple[int, ...]]  # Counted members and proof numbers.
    single: frozenset[str]  # Premise fields declared single-valued for this review.

    @property
    def denominator(self) -> int:
        return len(self.answers)

    def summary(self) -> Table:
        """Show frequencies and pending reasons. Keep full proofs in reviews."""
        context = next(iter(self.answers.values())).context
        title = (
            f"{context.question.relation} · reviewed tally · "
            f"{sum(self.counts.values())} of {self.denominator} counted · world {context.world}"
        )
        if self.single:
            title += " · single-valued premises " + ", ".join(sorted(self.single))
        else:
            title += " · exact premise opposition only"
        rows = []
        for value, count in self.counts.items():
            kind = value.kind if isinstance(value, Ref) else "literal"
            rows.append(("Counted", label(value), kind, str(count)))
        reasons = {
            "both": "disputed conclusion",
            "neither": "no support in this view",
            "against": "opposed conclusion",
            "mixed": "support and opposition for different values",
            "incomplete": "incomplete answer",
        }
        for reason, count in Counter(self.unresolved.values()).items():
            rows.append(("Pending", reasons.get(reason, reason), "—", str(count)))
        return Table(
            title, ("Status", "Value or reason", "Kind", "Members"), tuple(rows)
        )

    def __repr__(self):
        return repr(self.summary())

    def _repr_html_(self):
        return self.summary()._repr_html_()


def _single_relations(single):
    if isinstance(single, (str, bytes)):
        raise TypeError("Use a collection of relation names")
    single = frozenset(single)
    if any(not isinstance(name, str) or not name.strip() for name in single):
        raise TypeError("Use nonempty relation names")
    return single


def _review_premises(view, answer, table, single):
    """Review only the rules that contributed to the authorized explanation."""
    # One lookup per distinct question, even when proofs share a rule.
    # Keep the answers issued by this view so both sides can be explained.
    checked = {}

    def lookup(query):
        if query not in checked:
            checked[query] = view.ask(query)
        return checked[query]

    disputes = {}
    flags = defaultdict(dict)
    incomplete = set()
    for rule in answer.evidence:
        for term in rule.requires:
            query = term
            if term.relation in single:
                query = Question(
                    subject=term.subject, relation=term.relation, single=True
                )
            if lookup(query).balance == "incomplete":
                # A cycle on another value can block a wider query. Still
                # expose any opposition we can establish for the exact term.
                incomplete.add(rule.key)
                query = term
            if lookup(query).balance == "both":
                name = disputes.setdefault(query, f"D{len(disputes) + 1}")
                flags[rule.key][term] = name  # Several terms can share one dispute.

    # The same conclusion (even the same final rule) can have several
    # different proofs. Collect flags along each path, including nested rules.
    per_path = []
    pending = []
    affected = []
    for number, path in enumerate(answer.paths, 1):
        names = dict.fromkeys(d for key in path.sources for d in flags[key].values())
        per_path.append(tuple(names))
        if names:
            affected.append(number)
        if incomplete.intersection(path.sources):
            pending.append(number)

    title = table.title
    for message, numbers in (
        ("disputed premises", affected),
        ("incomplete review", pending),
    ):
        if numbers:
            noun = "path" if len(numbers) == 1 else "paths"
            title += f" · {message} on {noun} " + ", ".join(map(str, numbers))
    rows = []
    for row in table.rows:
        key = row[1]
        notes = [
            f"{name} {term.subject.key}.{term.relation} → {label(term.value)}"
            for term, name in flags[key].items()
        ]
        if key in incomplete:
            notes.append("incomplete review")
        rows.append((*row, ", ".join(notes) or "—"))
    return Explanation(
        title,
        (*table.columns, "Disputed premise"),
        tuple(rows),
        tuple(checked[q] for q in disputes),
        tuple(per_path),
        tuple(pending),
    )


def _value(value):
    # Keep references distinct from text, even when a client uses JSON.
    return value.model_dump() if isinstance(value, Ref) else value


def _compact(answer, *, explain):
    """Single-property result. Only a sole unopposed value earns 'value'."""
    status = {
        "for": "supported",
        "against": "opposed",
        "both": "conflict",
        "neither": "unknown",
        "mixed": "mixed",
        "incomplete": "incomplete",
        "withheld": "withheld",
    }[answer.balance]
    result = {"status": status}
    if status == "withheld":
        return result
    if status == "supported":
        # In particular a supported "no" means no. The balance alone says
        # only that somebody supported the literal.
        result["value"] = _value(answer.one())
    elif answer.values:
        result["values"] = [_value(v) for v in answer.values]
    if answer.opposed:
        result["opposed"] = [_value(v) for v in answer.opposed]
    if explain:
        # Include each proof record once. Retired records belong in history.
        result["evidence"] = sorted(row.key for row in answer.evidence)
    return result


class _CurrentSession(Session):
    def __init__(self, grant, *, strict):
        # Use the same authority, reader, cutoffs and snapshot as the
        # original session. Never look up a predecessor in the author's world.
        runtime = copy(grant._runtime)
        super().__init__(runtime, grant._focus)
        visible = tuple(
            v for row in runtime.rows if (v := available(row, self._focus)) is not None
        )
        self._strict = strict
        self._gaps = _factual_gaps(visible, self._focus.known) if strict else set()
        retired, latest = _corrections(visible, self._focus.known)
        self._superseded, self._instruction_gaps = _instructions(
            visible, self._focus.known
        )
        retired.update(self._superseded)
        self._originals = visible if retired and runtime.explain else ()
        if retired:
            # Detach only the factual correction links collapsed by WM-11.
            # Instructions keep their distinct supersedes links.
            runtime.rows = tuple(
                row._updated(target=None) if row.key in latest else row
                for row in visible
                if row.key not in retired
            )

    @reported(lambda result: f"status={result['status']}")
    def lookup(self, subject: str, property: str) -> dict:
        """Ask about one single-valued property using an exact subject key."""
        rt = self._runtime
        if not rt.disclose or self._focus.reader != rt.reader:
            return {"status": "withheld"}
        # Validate even absent names. An absent subject and a subject with
        # no visible testimony must produce the same result and diagnostic.
        key = Ref(key=subject, kind="Entity")
        ref = rt.world.refs.get(key.key)
        question = Question(subject=ref or key, relation=property, single=True)
        if ref is None:
            return _compact(Reading("neither"), explain=rt.explain)
        return _compact(self.ask(question), explain=rt.explain)

    @reported(answer_status)
    def ask(self, question: Question) -> Reading:
        rt = self._runtime
        answer = rt.query(rt.world, self._focus, question)
        fact_gap = slot(question) in self._gaps
        order_gap = slot(question) in self._instruction_gaps
        if answer.balance != "withheld" and (fact_gap or order_gap):
            limits = answer.limits
            if answer.context is not None and order_gap:
                limits += ("unresolved instruction predecessor",)
            if answer.context is not None and fact_gap:
                limits += ("unresolved factual predecessor",)
            answer = replace(
                answer,
                balance="incomplete",
                values=(),
                opposed=(),
                paths=(),
                limits=limits,
            )
        if answer.context is not None:
            history = answer.history
            if self._originals:
                # A collapsed chain never introduces a premise or removes a
                # slot. Restore just the slots selected for this question,
                # including the actual predecessor of each surviving record.
                selected = {slot(r.atom) for r in history}
                history = tuple(r for r in self._originals if slot(r.atom) in selected)
            policy = (
                "scratch@3"
                if any(isinstance(r, Instruction) for r in history)
                else "scratch@2"
            )
            if self._strict:
                policy += "+strict"
            answer = replace(
                answer,
                history=history,
                context=replace(answer.context, policy=policy),
            )
        result = Reading(**vars(answer))
        self._issued[id(result)] = result
        return result

    @reported(
        lambda result: (
            f"records={len(result.rows)} incomplete={result.proof_numbers is None}"
        )
    )
    def history(self, question: Question) -> History:
        """Show conditions and actual proof use in the authorized history."""
        answer = self.ask(question)
        if answer.context is None:
            raise PermissionError("No history available in this session")
        numbers, withdrawn = _history_indexes(answer)
        title = f"Evidence for {self._focus.reader} · {_history_term(question)}"
        if numbers is None:
            title += " · incomplete answer"
        # Preserve the earlier reader's first eight columns and record order.
        # Render the rule itself without looking up any additional evidence.
        instructions = any(isinstance(r, Instruction) for r in answer.history)
        rows = []
        for row in answer.history:
            receipt = row.origin.receipts[0]
            when = "unknown" if receipt.day is None else str(receipt.day)
            if receipt.latest is not None:
                when += f"–{receipt.latest}"
            requires = " and ".join(_history_term(term) for term in row.requires)
            use = _contribution(row, answer.paths, numbers, withdrawn)
            if numbers is not None and row.key in self._superseded:
                use = "Superseded"
            details = ()
            if instructions:
                predecessor = row.supersedes if isinstance(row, Instruction) else None
                details = (str(row.origin.issued), str(row.start), predecessor or "—")
            rows.append(
                (
                    row.key,
                    row.side,
                    f"{row.atom.subject.key}.{row.atom.relation}",
                    label(row.atom.value),
                    row.target or "—",
                    row.origin.author,
                    when,
                    str(receipt.recorded),
                    requires or "—",
                    ", ".join(row.assumptions) or "—",
                    use,
                    *details,
                )
            )
        columns = (
            "Record",
            "Side",
            "Claim",
            "Value",
            "Target",
            "Author",
            "Available",
            "Receipt logged",
            "Requires",
            "Assumptions",
            "Contribution",
        )
        if instructions:
            columns += ("Issued", "Effective", "Supersedes")
        return History(answer._title(title), columns, tuple(rows), numbers, withdrawn)

    @reported(
        lambda result: (
            f"paths={len(result.path_disputes)} disputes={len(result.disputes)} "
            f"incomplete_paths={len(result.incomplete_paths)}"
        )
    )
    def explain(self, answer, *, single=()) -> Explanation:
        """Flag direct opposition and competing values of declared single fields."""
        table = super().explain(answer)  # Require the issuing session and grant first.
        return _review_premises(self, answer, table, _single_relations(single))

    @reported(tally_status)
    def reviewed_tally(self, items, relation: str, *, single=()) -> ReviewedTally:
        """Count a single unopposed answer with at least one fully reviewed proof.

        Declare single-valued premise fields as for explain(). The roster,
        grant, and every member's original answer come from ordinary tally.
        """
        single = _single_relations(single)  # A generator must cover the whole roster.
        ordinary = tally(self, items, relation)
        pending = ordinary.unresolved.copy()
        counts = Counter()
        reviews = {}
        qualifying = {}
        for ref, answer in ordinary.answers.items():
            review = self.explain(answer, single=single)
            reviews[ref] = review
            if ref in pending:
                continue  # A proof cannot settle opposition to the conclusion.

            # Every path for an unopposed single answer supports the same value.
            # The printed numbers let the reader inspect exactly which ones qualify.
            paths = tuple(
                number
                for number, flags in enumerate(review.path_disputes, 1)
                if not flags and number not in review.incomplete_paths
            )
            if paths:
                qualifying[ref] = paths
                counts[answer.one()] += 1
            elif review.disputes and review.incomplete_paths:
                pending[ref] = "disputed premise and incomplete review"
            elif review.disputes:
                pending[ref] = "disputed premise"
            else:
                pending[ref] = "incomplete review"
        return ReviewedTally(
            dict(counts), pending, ordinary.answers, reviews, qualifying, single
        )


class WorldModel(OriginalWorld):
    """Represent one world, its evidence and the views available to readers.

    Use from_events() for a complete history or add evidence as it arrives.
    A branch keeps the same reasoning rules and can evolve independently.
    """

    @classmethod
    @reported(lambda world: f"records={len(world.cosmos.statements)}")
    def from_events(cls, events: Iterable[dict]) -> Self:
        """Build a fresh world from an unordered, complete collection of events."""
        return load(cls, events)

    @reported()
    def get_or_create(
        self, name: str, *, kind: str = "Entity", key: str | None = None
    ) -> Entity:
        """Reuse only an exact identity. A name alone cannot merge two keys."""
        identity = Ref(key=name if key is None else key, kind=kind)
        old = self.cosmos.entities.get(identity.key)
        if old is None:
            return self.entity(name, kind=kind, key=identity.key)
        if old.name != name or old.kind != kind:
            raise ValueError("Existing key has a different name or kind")
        return old

    @reported()
    def withdraw(
        self,
        target: str,
        *,
        key: str,
        origin: Origin | None = None,
        start=_UNSET,
        stop=_UNSET,
    ) -> Statement:
        """Withdraw the target literal for its original or an explicit interval."""
        return self.cosmos.withdraw(
            target,
            key=key,
            origin=local() if origin is None else origin,
            start=start,
            stop=stop,
        )

    @reported(lambda row: f"replacement={row.supersedes is not None}")
    def instruct(
        self, subject, scope, value, *, key, origin=None, start=None, supersedes=None
    ):
        """Issue a direction. Only an explicit same-issuer link replaces another."""
        origin = local() if origin is None else origin
        start = origin.issued if start is None else start
        if start < origin.issued:
            raise ValueError("An instruction cannot take effect before issue")
        if supersedes is not None:
            prior = self.cosmos.statements.get(supersedes)
            if (
                not isinstance(prior, Instruction)
                or prior.atom.subject is not subject.ref
                or prior.atom.relation != scope
                or prior.origin.author != origin.author
                or prior.origin.issued > origin.issued
                or prior.start > start
            ):
                raise ValueError(
                    "Expected an earlier instruction from this issuer in this scope"
                )
        # Use the same handle, key, origin and atom checks as all other
        # statements. Store the link on the immutable row so branches retain it.
        row = self.relate(subject, scope, value, key=key, origin=origin, start=start)
        order = Instruction(**vars(row), supersedes=supersedes)
        self.cosmos.statements[row.key] = order
        return order

    def branch(self, name):
        return WorldModel(self.cosmos.branch(name))

    @reported(lambda view: f"explain={view._runtime.explain}")
    def scratch_session(
        self,
        *,
        allow: set[str] | frozenset[str] | str,
        positions: set[str] | frozenset[str] = frozenset(),
        reader: str = "caller",
        day: int = 0,
        known: int | None = None,
        archive: int | None = None,
        explain: bool = True,
        assumptions=(),
        strict: bool = False,
    ) -> _CurrentSession:
        """Freeze grants and time. Strict mode requires every factual predecessor."""
        if type(strict) is not bool:
            raise TypeError("Use a boolean for strict")
        grant = super().scratch_session(
            allow=allow,
            positions=positions,
            reader=reader,
            day=day,
            known=known,
            archive=archive,
            explain=explain,
            assumptions=assumptions,
        )
        return _CurrentSession(grant, strict=strict)

    # A short name for new callers. Both spellings require an explicit grant.
    view = scratch_session


# Keep the short preview spelling as an alias to the very same class.
# Both names construct the same objects, including on a branch.
World = WorldModel
