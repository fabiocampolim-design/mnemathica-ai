"""Turn unordered, named observations into a fresh authoring world.

Loading has no reader, question or expected answer. An author can therefore
load one history once and ask about several dates or audiences afterwards.
Only literal-valued records belong here. The Python authoring API also
supports entity references, rules and confirmed positions.
"""

from graphlib import CycleError, TopologicalSorter
from typing import Literal

from .model import Day, Origin, Record, Text, ValidationError, local


class EventError(ValueError):
    """Point to the input row even when its predecessor was loaded first."""

    def __init__(self, index: int, field: str, code: str, hint: str):
        self.index, self.field, self.code, self.hint = index, field, code, hint
        # A tool may show this message to a client. Never interpolate a
        # submitted identifier, an arbitrary field name or the record itself.
        super().__init__(f"events[{index}].{field} ({code}) {hint}")


class _Event(Record):
    """Keep omitted dates distinguishable from an explicitly open end."""

    id: Text
    subject: Text
    property: Text
    value: Text | None = None
    kind: Literal["fact", "opposition", "correction", "withdraw", "instruction"] = (
        "fact"
    )
    origin: Origin | None = None
    start: Day | None = None
    stop: Day | None = None
    target: Text | None = None
    supersedes: Text | None = None

    @property
    def prior(self):
        # Validate link types before using this convenience property.
        return self.supersedes if self.kind == "instruction" else self.target


def _parse(index, row):
    if not isinstance(row, dict) or not all(isinstance(k, str) for k in row):
        raise EventError(index, "record", "object", "Supply one named event object.")
    # JSON represents receipts as an array. Copy just the changed containers
    # so neither a successful load nor a failed one mutates caller data.
    origin = row.get("origin")
    # Python authors can pass an Origin directly. Validate a fresh copy too,
    # since the historical model_copy(update=...) can bypass field checks.
    if isinstance(origin, Origin):
        origin = origin.model_dump(mode="json")
        row = row | {"origin": origin}
    if isinstance(origin, dict) and isinstance(origin.get("receipts"), list):
        row = row | {"origin": origin | {"receipts": tuple(origin["receipts"])}}
    try:
        event = _Event(**row)
    except ValidationError as exc:
        error = exc.errors()[0]
        path = error["loc"]
        if error["type"] == "extra_forbidden":
            # The final field name is user input. The preceding path comes
            # from the fixed record schema, so it is safe to return.
            path = (*path[:-1], "unexpected")
        field = ".".join(map(str, path)) or "record"
        raise EventError(index, field, error["type"], error["msg"]) from None

    if "origin" in row and event.origin is None:
        raise EventError(
            index,
            "origin",
            "missing",
            "Supply the origin or omit it for a local example.",
        )
    if "start" in row and event.start is None:
        raise EventError(
            index, "start", "missing", "Supply an integer day or omit start."
        )
    if event.kind != "withdraw" and event.value is None:
        raise EventError(index, "value", "missing", "Supply a nonblank literal.")
    if event.kind != "instruction" and event.supersedes is not None:
        raise EventError(
            index, "supersedes", "wrong_link", "Only instructions use supersedes."
        )
    if event.kind in ("correction", "withdraw"):
        if event.target is None:
            raise EventError(
                index, "target", "missing", "Name the earlier factual record."
            )
    elif event.target is not None:
        raise EventError(
            index,
            "target",
            "wrong_link",
            "Use supersedes for instructions or choose correction or withdraw.",
        )
    if event.kind == "instruction" and event.stop is not None:
        raise EventError(
            index, "stop", "unsupported", "Replace an instruction explicitly."
        )
    return event


def _ordered(events):
    """Check the whole dependency graph, even for records no reader will see."""
    if isinstance(events, (str, bytes, dict)):
        raise TypeError("Supply an iterable of event objects.")
    rows = {}
    for index, data in enumerate(events):
        event = _parse(index, data)
        if event.id in rows:
            raise EventError(
                index, "id", "duplicate", "Give each record a distinct ID."
            )
        rows[event.id] = index, event

    # Sorting by ID makes the history reproducible across input permutations.
    # It never assigns priority to one assertion over another.
    graph = TopologicalSorter()
    for key in sorted(rows):
        index, event = rows[key]
        prior = event.prior
        if prior is None:
            graph.add(key)
            continue
        field = "supersedes" if event.kind == "instruction" else "target"
        if prior not in rows:
            raise EventError(
                index,
                field,
                "missing_target",
                "Include the predecessor in the history.",
            )
        old = rows[prior][1]
        if (old.subject, old.property) != (event.subject, event.property):
            raise EventError(
                index, field, "cross_slot", "Keep the same subject and property."
            )
        if (old.kind == "instruction") != (event.kind == "instruction"):
            raise EventError(
                index,
                field,
                "wrong_kind",
                "Keep factual and instruction links separate.",
            )
        if event.kind == "correction" and old.kind == "withdraw":
            raise EventError(
                index, field, "wrong_kind", "A withdrawal has no assertion to correct."
            )
        graph.add(key, prior)
    try:
        for key in graph.static_order():
            yield rows[key]
    except CycleError as exc:
        index, event = rows[exc.args[1][0]]
        field = "supersedes" if event.kind == "instruction" else "target"
        raise EventError(
            index, field, "cycle", "Remove the circular predecessor link."
        ) from None


def _insert(world, index, event):
    """Delegate every insertion to the same checks as handwritten evidence."""
    origin = event.origin or local(source=event.id)
    options = {"key": event.id, "origin": origin}
    subject = world.get_or_create(event.subject)
    if event.prior is not None:
        old = world.cosmos.statements[event.prior]
        if old.origin.author != origin.author:
            raise EventError(
                index,
                "origin.author",
                "issuer",
                "Only the same issuer can revise a record.",
            )
        if old.origin.issued > origin.issued:
            raise EventError(
                index, "origin.issued", "chronology", "Issue the predecessor first."
            )

    if event.kind == "correction":
        for field in ("start", "stop"):
            if field in event.model_fields_set and getattr(old, field) != getattr(
                event, field
            ):
                raise EventError(
                    index, field, "scope", "A correction inherits both validity dates."
                )
        world.correct(event.target, event.value, **options)
        return

    if event.kind == "withdraw":
        # A withdrawal cancels one specific assertion, even if its literal is
        # the word "withdraw". A withdrawal of that withdrawal undoes it.
        if event.value is not None and event.value != old.atom.value:
            raise EventError(
                index, "value", "literal", "Omit value to inherit the target literal."
            )
        dates = {
            k: getattr(event, k)
            for k in ("start", "stop")
            if k in event.model_fields_set
        }
        world.withdraw(event.target, **dates, **options)
        return

    if event.kind == "instruction":
        start = origin.issued if event.start is None else event.start
        if start < origin.issued or (event.prior is not None and start < old.start):
            raise EventError(
                index, "start", "chronology", "Check issue and prior effective dates."
            )
        world.instruct(
            subject,
            event.property,
            event.value,
            start=start,
            supersedes=event.supersedes,
            **options,
        )
        return

    world.relate(
        subject,
        event.property,
        event.value,
        start=event.start or 0,
        stop=event.stop,
        side="-" if event.kind == "opposition" else "+",
        **options,
    )


def load(world_type, events):
    # Nothing becomes visible to the caller until every insertion succeeds.
    # A failure discards this private candidate, including newly made handles.
    candidate = world_type()
    for index, event in _ordered(events):
        try:
            _insert(candidate, index, event)
        except ValidationError as exc:
            # Date inheritance can create an empty interval even if the
            # supplied date was a perfectly valid nonnegative integer.
            if exc.errors()[0]["msg"] != "Empty validity interval":
                raise EventError(
                    index, "record", "invalid", "Check the statement fields."
                ) from None
            raise EventError(
                index, "stop", "interval", "The end must be later than the start."
            ) from None
    return candidate
