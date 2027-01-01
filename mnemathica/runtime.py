"""Bounded reasoning over a projection authorized by a trusted Python caller."""

from dataclasses import dataclass, replace
from graphlib import CycleError, TopologicalSorter
from itertools import product

from .model import (
    Atom,
    Cosmos,
    Day,
    Position,
    Question,
    Record,
    Ref,
    Statement,
    Text,
    reported,
)


class Focus(Record):
    reader: Text
    day: Day = 0  # When the proposition applies.
    known: Day = 0  # What could have reached this reader by then.
    archive: Day | None = None  # None uses the entire supplied archive.


@dataclass(frozen=True)
class Path:
    """One way to reach a conclusion. Distinct paths can share a source."""

    conclusion: Atom
    side: str
    sources: tuple[str, ...]
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class Context:
    world: str
    focus: Focus
    question: Question
    policy: str = "scratch@1"


@dataclass(frozen=True)
class Answer:
    balance: str
    values: tuple[Ref | str, ...] = ()
    opposed: tuple[Ref | str, ...] = ()
    paths: tuple[Path, ...] = ()
    history: tuple[Statement, ...] = ()
    limits: tuple[str, ...] = ()
    context: Context | None = None

    @property
    def evidence(self):
        # Keep the order in which records appear in the selected history.
        # A proof can reuse one record without making it independent support.
        used = {key for path in self.paths for key in path.sources}
        return tuple(row for row in self.history if row.key in used)


def answer_status(answer):
    """Report only what the returned answer authorizes, after all filtering."""
    status = f"balance={answer.balance}"
    if answer.balance == "withheld":
        return status
    status += f" supported={len(answer.values)} opposed={len(answer.opposed)}"
    if answer.context is not None:
        focus = answer.context.focus
        archive = "all" if focus.archive is None else focus.archive
        status += f" day={focus.day} known={focus.known} archive={archive}"
        status += f" paths={len(answer.paths)} records={len(answer.history)}"
        if answer.limits:
            status += " limits=" + ", ".join(answer.limits)
    return status


def available(row, focus):
    """Only the selected participant's qualifying receipt may leave this function."""
    # There are three different questions here. Was the statement about
    # this day? Could the reader have received it by the knowledge cutoff?
    # Had both the report and its receipt been logged by the archive cutoff?
    o = row.origin
    if not (row.start <= focus.day and (row.stop is None or focus.day < row.stop)):
        return None
    if o.issued > focus.known or (
        focus.archive is not None and o.recorded > focus.archive
    ):
        return None
    for r in o.receipts:
        if r.reader != focus.reader or r.kind == "scheduled":
            continue
        if focus.archive is not None and r.recorded > focus.archive:
            continue
        if r.day is not None and r.day > focus.known:
            continue
        # Retain uncertain deliveries for the evaluator. Dropping one here
        # would turn "we cannot tell" into a misleading absence of evidence.
        origin = o._updated(receipts=(r,))
        return row._updated(origin=origin)
    return None


def slot(term):
    return term.subject, term.relation


def evaluate(visible, question, assumptions, explain, known):
    """Positive ground conjunctions, explicit opposition and scoped corrections.

    No inference from silence. A disputed premise still has a positive route.
    Every alternative produces its own path. Suitable only for small examples.
    """
    wanted = {slot(question)}
    # Discover the relevant slots from visible rules only.
    while True:
        more = {
            slot(p) for row in visible if slot(row.atom) in wanted for p in row.requires
        }
        if more <= wanted:
            break
        wanted.update(more)
    history = tuple(row for row in visible if slot(row.atom) in wanted)
    keys = {r.key for r in history}
    limits = set()
    active = []
    suppressed = set()
    # Insertion validation requires an existing target, so this is a
    # topological traversal. Independent evidence never wins by insertion order.
    for row in reversed(history):
        if row.key in suppressed:
            continue
        receipt = row.origin.receipts[0]
        if receipt.day is None or receipt.latest is not None and known < receipt.latest:
            limits.add("unknown availability")
            continue
        if row.target:
            if row.target not in keys:
                limits.add("unresolved correction")
            suppressed.add(row.target)
        if row.side != "withdraw" and assumptions.issuperset(row.assumptions):
            active.append(row)

    def derive(term, ancestors):
        # The ancestors belong to this proof branch only. Sibling premises
        # can legitimately use the same record without forming a cycle.
        for row in active:
            if (
                slot(row.atom) != slot(term)
                or term.value is not None
                and row.atom.value != term.value
            ):
                continue
            if row.key in ancestors:
                limits.add("cyclic rule")
                continue
            # Each premise needs a positive route. Opposition is reported
            # separately in a review. The Cartesian product gives one proof
            # for each choice of a route through *every* premise. With no
            # premises it yields one empty choice, i.e. a direct report.
            groups = [
                [p for p in derive(premise, ancestors | {row.key}) if p.side == "+"]
                for premise in row.requires
            ]
            for joint in product(*groups):
                sources = (row.key,) + tuple(k for p in joint for k in p.sources)
                needs = row.assumptions + tuple(a for p in joint for a in p.assumptions)
                yield Path(
                    row.atom,
                    row.side,
                    tuple(dict.fromkeys(sources)),
                    tuple(dict.fromkeys(needs)),
                )

    paths = tuple(sorted(derive(question, set()), key=lambda path: path.sources))
    # A partial proof list might hide a conflict. Return the reason within
    # the explanation grant and leave all candidate conclusions unsettled.
    if limits:
        return Answer(
            "incomplete",
            history=history if explain else (),
            limits=tuple(sorted(limits)) if explain else (),
        )
    yes = tuple(dict.fromkeys(p.conclusion.value for p in paths if p.side == "+"))
    no = tuple(dict.fromkeys(p.conclusion.value for p in paths if p.side == "-"))
    if set(yes).intersection(no) or question.single and len(yes) > 1:
        balance = "both"
    elif yes and no:
        balance = "mixed"  # Opposite signs for distinct values in a set-valued query.
    elif yes:
        balance = "for"
    elif no:
        balance = "against"
    else:
        balance = "neither"
    return Answer(
        balance, yes, no, paths if explain else (), history if explain else ()
    )


@dataclass(frozen=True)
class PositionView:
    current: str
    last_shared: tuple[str, ...] = ()
    history: tuple[Position, ...] = ()


def _current_position(rows: tuple[Position, ...], day: int) -> str:
    """Resolve the granted confirmations. Each has one effect and one end date."""
    events = {p.key: p for p in rows if p.effect != "publication" and p.start <= day}
    order = TopologicalSorter()
    for event in events.values():
        order.add(event.key)
        for target in event.targets:
            if target not in events or events[target].start > event.start:
                return "incomplete"
            # Visit the change before its targets, even on the same day.
            order.add(target, event.key)
    try:
        order.prepare()
    except CycleError:
        return "incomplete"

    masked = set()
    stances = set()
    while order.is_active():
        # Keep the original reader's stable order within each layer.
        ready = sorted(order.get_ready())
        for key in ready:
            event = events[key]
            active = day < event.stop
            if active and key not in masked:
                stances.add(event.stance)
            if event.effect == "replace":
                # Retirement survives both expiry and later changes.
                masked.update(event.targets)
            elif event.effect == "temporary" and active:
                # A superseded override may itself still hide a predecessor.
                if key in masked and set(event.targets) - masked:
                    return "unresolved lifetime"
                masked.update(event.targets)
        order.done(*ready)
    return "disputed" if len(stances) > 1 else next(iter(stances), "unconfirmed")


class Runtime:
    """A trusted harness issues grants per world, reader and evidence snapshot.

    A grant to disclose a result covers observable differences for the selected
    input slice. Grant explanation separately, including quoted text and links.
    This object is trusted, not a sandbox for arbitrary Python.
    """

    def __init__(
        self,
        world: Cosmos,
        reader: str,
        *,
        allowed=(),
        disclose=False,
        explain=False,
        assumptions=(),
        resources=None,
        read=(),
        release=(),
    ):
        if type(disclose) is not bool or type(explain) is not bool:
            raise TypeError("Disclosure grants must be boolean")
        if any(
            isinstance(group, (str, bytes))
            for group in (allowed, assumptions, read, release)
        ):
            raise TypeError("Supply a collection of keys, not a single string")
        self.world = world
        self.reader = reader
        keys = frozenset(allowed)
        self.rows = tuple(r for k, r in world.statements.items() if k in keys)
        self.positions = tuple(r for k, r in world.positions.items() if k in keys)
        self.disclose = disclose
        self.explain = explain
        self.assumptions = frozenset(assumptions)
        self.resources = dict(resources or {})
        self.read = frozenset(read)
        self.release = frozenset(release)

    @reported(answer_status)
    def query(self, world: Cosmos, focus: Focus, question: Question) -> Answer:
        if world is not self.world or focus.reader != self.reader or not self.disclose:
            return Answer("withheld")
        world.check_refs(question)
        visible = [v for r in self.rows if (v := available(r, focus)) is not None]
        answer = evaluate(
            visible, question, self.assumptions, self.explain, focus.known
        )
        if self.explain:
            return replace(answer, context=Context(world.name, focus, question))
        return answer

    @reported(lambda result: f"current={result.current}")
    def position(self, world, focus, holder, topic):
        """One audience stream. Only an explicit confirmation can establish current."""
        if world is not self.world or focus.reader != self.reader or not self.disclose:
            return PositionView("withheld")
        world.check_refs(topic)
        if world.refs.get(holder.key) is not holder:
            raise ValueError("Unknown holder")
        rows = tuple(
            p
            for p in self.positions
            if (p.holder, p.topic, p.audience) == (holder, topic, focus.reader)
            and p.released <= focus.known
            and (focus.archive is None or p.recorded <= focus.archive)
        )
        shared = [p for p in rows if p.effect == "publication"]
        latest = max((p.released for p in shared), default=None)
        return PositionView(
            _current_position(rows, focus.day),
            tuple(p.stance for p in shared if p.released == latest),
            rows if self.explain else (),
        )

    @reported(lambda result: "no result" if result is None else "released")
    def fetch(self, world, focus, name):
        """Only simulated resource callbacks live here. No handles enter the world."""
        if (
            world is not self.world
            or focus.reader != self.reader
            or name not in self.read
            or name not in self.release
            or name not in self.resources
        ):
            return None
        return self.resources[name]()
