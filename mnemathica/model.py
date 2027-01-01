"""Trusted authoring API. No singleton, clock, credentials or backing store.

An entity handle belongs to the author. A reference in a proposition contains
only identity and kind, never the handle or a way back to the world.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from contextvars import ContextVar
from copy import copy, deepcopy
from dataclasses import MISSING, dataclass, field, fields, replace
from functools import cache, wraps
from typing import (
    Literal,
    NewType,
    Self,
    dataclass_transform,
    get_args,
    get_origin,
    get_type_hints,
)

Text = NewType("Text", str)
Day = NewType("Day", int)

# One line per public operation. Intermediate results can be misleading
# (e.g. before instruction gaps are applied) or outside the final grant.
_reporting = ContextVar("worldmodel_reporting", default=False)


def _emit(name, status):
    # A closed stderr must never send data to stdout, mask a refusal or
    # make a completed edit appear to have failed.
    if sys.stderr is not None:
        try:
            print("WorldModel", name, status, file=sys.stderr)
        except OSError, ValueError:
            pass


def reported(summary=None):
    """Only summarize approved fields of the final result, never raw arguments."""

    def decorate(operation):
        @wraps(operation)
        def call(*args, **kwargs):
            if _reporting.get():
                return operation(*args, **kwargs)
            token = _reporting.set(True)
            try:
                result = operation(*args, **kwargs)
            except Exception as error:
                # Exception messages can contain source data or identifiers.
                _emit(operation.__name__, f"failed {type(error).__name__}")
                raise
            finally:
                _reporting.reset(token)
            _emit(operation.__name__, summary(result) if summary else "ok")
            return result

        return call

    return decorate


class ValidationError(ValueError):
    """Report field paths to the caller without echoing submitted evidence."""

    def __init__(self, problems):
        self._problems = problems
        super().__init__(
            "; ".join(
                f"{'.'.join(map(str, path)) or 'record'}: {reason}"
                for path, _, reason in problems
            )
        )

    def errors(self):
        return [
            {"loc": path, "type": code, "msg": reason}
            for path, code, reason in self._problems
        ]


@cache
def _shape(kind):
    """Resolve the few field annotations once, independent of caller data."""
    args = get_args(kind)
    optional = type(None) in args
    if optional:
        args = tuple(t for t in args if t is not type(None))
        if len(args) == 1:
            kind = args[0]
            args = get_args(kind)
    return optional, kind, get_origin(kind), args


def _read(kind, value, path, problems):
    """The field shapes used in these records. Collect sibling errors together."""

    def reject(code, reason):
        problems.append((path, code, reason))

    optional, kind, origin, args = _shape(kind)
    if optional and value is None:
        return None

    if args == (Ref, Text):
        # An entity reference and a string with the same spelling are distinct.
        failures = []
        ref = _read(Ref, value, (*path, "Ref"), failures)
        if not failures:
            return ref
        text = _read(Text, value, (*path, "constrained-str"), failures)
        if text is None:
            problems.extend(failures)
        return text

    if origin is tuple:
        if not isinstance(value, tuple):
            return reject("tuple_type", "Expected a tuple")
        return tuple(
            _read(args[0], item, (*path, i), problems) for i, item in enumerate(value)
        )

    constrained = kind is Text or (origin is Literal and isinstance(args[0], str))
    if constrained and isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return reject("string_unicode", "Invalid Unicode")

    if origin is Literal:
        # Atom.single historically normalizes numeric zero to False.
        for allowed in args:
            if value == allowed:
                return allowed
        return reject("literal_error", f"Expected one of {args!r}")

    if kind is Text or kind is str:
        if not isinstance(value, str):
            return reject("string_type", "Expected text")
        text = str.__str__(value)
        if kind is Text and not text:
            return reject("string_too_short", "Expected nonempty text")
        # Python also treats four ASCII separators as whitespace. The
        # original Unicode nonblank constraint accepts those separators.
        if kind is Text and not re.search(r"\S|[\x1c-\x1f]", text):
            return reject("string_pattern_mismatch", "Expected nonblank text")
        return text
    if kind is Day:
        if not isinstance(value, int) or isinstance(value, bool):
            return reject("int_type", "Expected an integer day")
        day = int.__int__(value)
        if day < 0:
            return reject("greater_than_equal", "Expected a nonnegative day")
        return day
    if kind is bool:
        if type(value) is not bool:
            return reject("bool_type", "Expected a boolean")
        return value

    # Reuse trusted nested objects. Rebuilding references here would detach
    # the statement from its world. Still recheck dates and predecessor links.
    if isinstance(value, kind):
        try:
            value._check()
        except ValueError as error:
            return reject("value_error", str(error))
        return value
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        try:
            return kind(**value)
        except ValidationError as error:
            problems.extend(
                (path + loc, code, msg) for loc, code, msg in error._problems
            )
            return None
    return reject("model_type", f"Expected {kind.__name__} or a dictionary")


def _frozen(self, name, *args):
    raise ValidationError([((name,), "frozen_instance", "Record is frozen")])


@dataclass_transform(frozen_default=True, kw_only_default=True)
class Record:
    """Frozen keyword-only records with strict construction and field locations."""

    # Keep bookkeeping out of vars(row), equality, hashes and serialized data.
    __slots__ = ("model_fields_set",)

    def __init_subclass__(cls):
        super().__init_subclass__()
        dataclass(frozen=True, kw_only=True)(cls)
        initialize = cls.__init__
        types = get_type_hints(cls)
        required = {f.name for f in fields(cls) if f.default is MISSING}

        @wraps(initialize)
        def validated(self, /, **data):
            problems = []
            for name, kind in types.items():
                if name in data:
                    data[name] = _read(kind, data[name], (name,), problems)
                elif name in required:
                    problems.append(((name,), "missing", "Required field"))
            for name in data:
                if name not in types:
                    problems.append(((name,), "extra_forbidden", "Unexpected field"))
            if problems:
                raise ValidationError(problems)
            object.__setattr__(self, "model_fields_set", set(data))
            initialize(self, **data)
            try:
                self._check()
            except ValueError as error:
                raise ValidationError([((), "value_error", str(error))]) from error

        cls.__init__ = validated
        # Keep frozen edits in the same ValueError family as invalid inputs.
        cls.__setattr__ = cls.__delattr__ = _frozen

    def _check(self):
        """Subclasses check relationships after all individual fields are valid."""

    def __str__(self):
        return " ".join(f"{k}={v!r}" for k, v in vars(self).items())

    def _updated(self, **changes) -> Self:
        """Run the concrete record's constructor with the requested changes."""
        supplied = {name: getattr(self, name) for name in self.model_fields_set}
        return type(self)(**(supplied | changes))

    def __setstate__(self, state):
        # copy and deepcopy restore the ordinary fields and the separate slot.
        data, slots = state
        vars(self).update(data)
        object.__setattr__(self, "model_fields_set", slots["model_fields_set"])

    def model_copy(self, *, update=None, deep=False) -> Self:
        """Compatibility for historical callers. Updates here are unchecked."""
        result = deepcopy(self) if deep else copy(self)
        supplied = self.model_fields_set.copy()
        if update:
            vars(result).update(update)
            supplied.update(update)
        object.__setattr__(result, "model_fields_set", supplied)
        return result

    def model_dump(self, *, mode="python"):
        """Historical observers request lists for JSON and tuples in Python."""

        def dump(value):
            if isinstance(value, Record):
                return value.model_dump(mode=mode)
            if isinstance(value, tuple):
                return (list if mode == "json" else tuple)(map(dump, value))
            return value

        return {f.name: dump(getattr(self, f.name)) for f in fields(self)}

    def model_dump_json(self):
        """Preserve the field order and exact UTF-8 content used for replay."""
        text = json.dumps(self.model_dump(), ensure_ascii=False, separators=(",", ":"))
        text.encode("utf-8")  # Unrestricted quotes can contain lone surrogates.
        return text


class Ref(Record):
    """A stable key and a category label. Two worlds may reuse the same text."""

    key: Text
    kind: Text


class Question(Record):
    """Leave value open to ask which values have evidence on either side."""

    subject: Ref
    relation: Text
    # None asks for all values. A literal "home" and a place named home differ.
    value: Ref | Text | None = None
    single: bool = False


class Atom(Question):
    # A statement needs a definite object, even when the eventual question
    # asks for every supported object. Cardinality belongs to the question.
    value: Ref | Text = field()  # Required even though Question defaults to None.
    single: Literal[False] = False


class Receipt(Record):
    """One reader's delivery evidence, including its own recording date.

    A scheduled delivery is only a plan. An unknown receipt has no day.
    A reconstructed receipt can narrow the day to an inclusive range.
    """

    reader: Text
    day: Day | None
    recorded: Day
    source: Text
    latest: Day | None = None
    kind: Literal["observed", "scheduled", "reconstructed", "unknown", "stipulated"] = (
        "observed"
    )

    def check_date(self) -> Self:
        if (self.day is None) != (self.kind == "unknown"):
            raise ValueError("Use an explicit unknown for an undated receipt")
        if self.kind in {"observed", "reconstructed"} and self.day > self.recorded:
            raise ValueError("Cannot observe future delivery")
        if self.latest is not None and (
            self.kind != "reconstructed"
            or self.day is None
            or not self.day <= self.latest <= self.recorded
        ):
            raise ValueError("Invalid reconstructed interval")
        return self

    _check = check_date


class Origin(Record):
    """The locator identifies the source. It does not authorize a read."""

    author: Text
    source: Text
    issued: Day
    recorded: Day
    receipts: tuple[Receipt, ...]
    quote: str = ""
    kind: Literal["report", "stipulation", "observation", "reconstruction"] = "report"

    def check_receipts(self) -> Self:
        if self.recorded < self.issued:
            raise ValueError("Record cannot precede issue")
        seen = set()
        for receipt in self.receipts:
            if receipt.kind == "scheduled":
                continue
            if receipt.reader in seen:
                raise ValueError("Multiple actual receipts require a richer profile")
            seen.add(receipt.reader)
            if receipt.day is not None and receipt.day < self.issued:
                raise ValueError("Receipt before issue")
        return self

    _check = check_receipts


_UNSET = object()


@reported(lambda origin: f"stipulated receipts={len(origin.receipts)}")
def local(author="caller", source="scratch", day=0, reader=_UNSET, *, readers=_UNSET):
    """Stipulate a report issued and recorded on the given day.

    A single reader (default caller) or a list or tuple receives it that day.
    A mapping gives the delivery day for each reader. Each receipt is
    recorded upon delivery. Use explicit records for real observations
    or different logging dates. A receipt never grants permission.
    """
    if readers is _UNSET:
        readers = ("caller",) if reader is _UNSET else (reader,)
    elif reader is not _UNSET:
        raise TypeError("Choose either reader or readers")
    if isinstance(readers, Mapping) and readers:
        deliveries = readers.items()
    elif isinstance(readers, (tuple, list)) and readers:
        deliveries = ((name, day) for name in readers)
    else:
        raise TypeError("Supply a nonempty list, tuple or mapping of readers")
    return Origin(
        author=author,
        source=source,
        issued=day,
        recorded=day,
        kind="stipulation",
        receipts=tuple(
            Receipt(
                reader=name,
                day=arrival,
                recorded=arrival,
                source=source,
                kind="stipulated",
            )
            for name, arrival in deliveries
        ),
    )


class Position(Record):
    """One explicit position event. Never inferred from the balance of testimony."""

    key: Text
    holder: Ref
    topic: Atom
    audience: Text
    stance: Literal["accept", "reject", "suspended"]
    cause: Text
    start: Day
    released: Day
    recorded: Day
    effect: Literal["publication", "initial", "temporary", "replace"] = "publication"
    stop: Day | None = None
    targets: tuple[Text, ...] = ()

    def check_shape(self) -> Self:
        if self.recorded < self.released:
            raise ValueError("Release recorded before it happened")
        if bool(self.targets) != (self.effect in ("temporary", "replace")):
            raise ValueError("Invalid predecessor list")
        if self.effect == "publication":
            if self.stop is not None:
                raise ValueError("Publication supplies no confirmation interval")
        elif self.stop is None or self.stop <= self.start:
            raise ValueError("Confirmation needs a finite interval")
        return self

    _check = check_shape


class Statement(Record):
    """One assertion, opposition or withdrawal and the conditions on its use.

    A correction is another assertion carrying an explicit predecessor ID.
    Its new value is separate from its polarity. Changing 'yes' to 'no'
    can therefore leave the polarity positive throughout a chain.
    """

    key: Text
    atom: Atom
    origin: Origin
    start: Day
    stop: Day | None = None  # First day outside the applicability interval.
    side: Literal["+", "-", "withdraw"] = "+"
    target: Text | None = None
    # A nonempty tuple denotes a ground rule. All premises are required.
    requires: tuple[Atom, ...] = ()
    assumptions: tuple[Text, ...] = ()

    def check_shape(self) -> Self:
        if self.stop is not None and self.stop <= self.start:
            raise ValueError("Empty validity interval")
        if self.target and self.requires:
            raise ValueError("Conditional corrections need an explicit policy")
        if self.side == "withdraw" and (not self.target or self.assumptions):
            raise ValueError("Withdrawal needs one target and no assumptions")
        return self

    _check = check_shape


class Instruction(Statement):
    """An issuer's direction for one subject and scope, without action authority."""

    supersedes: str | None = None


@dataclass(frozen=True)
class Entity:
    """Convenience handle. Display names are not used to reconcile identities."""

    name: str
    key: str | None = None
    kind: str = field(default="Entity", kw_only=True)
    _world: Cosmos | None = field(default=None, repr=False, kw_only=True)

    @property
    def ref(self) -> Ref:
        if self._world is None:
            raise ValueError("Add the entity to a cosmos first")
        return self._world.refs[self.key]

    def ask(self, relation, value=None, *, single=False):
        if isinstance(value, Entity):
            value = value.ref
        return Question(subject=self.ref, relation=relation, value=value, single=single)

    @reported()
    def report(self, subject, relation, value, *, origin=None, **options):
        if origin is None:
            origin = local(self.ref.key)
        if origin.author != self.ref.key:
            raise ValueError("Author mismatch")
        return self._world.relate(subject, relation, value, origin=origin, **options)


@dataclass(frozen=True)
class Person(Entity):
    kind: Literal["Person"] = field(default="Person", init=False)


@dataclass(frozen=True)
class Agent(Entity):
    kind: Literal["Agent"] = field(default="Agent", init=False)


@dataclass(frozen=True)
class Computer(Entity):
    kind: Literal["Computer"] = field(default="Computer", init=False)


@dataclass(frozen=True)
class Project(Entity):
    kind: Literal["Project"] = field(default="Project", init=False)

    def add_participant(self, participant, **options):
        return self._world.relate(self, "has_participant", participant, **options)

    def participants(self):
        return self.ask("has_participant")

    def previous_names(self):
        return self.ask("previous_name")


class Cosmos:
    """Single-writer construction in ordinary memory. Only immutable rows are shared."""

    def __init__(self, name="scratch"):
        self.name = name
        self.refs: dict[str, Ref] = {}
        self.entities: dict[str, Entity] = {}
        self.statements: dict[str, Statement] = {}
        self.positions: dict[str, Position] = {}

    @reported()
    def add(self, entity: Entity):
        key = entity.name if entity.key is None else entity.key
        if entity._world is not None or key in self.refs:
            raise ValueError("Use a fresh handle and a distinct local key")
        self.refs[key] = Ref(key=key, kind=entity.kind)
        handle = replace(entity, key=key, _world=self)
        self.entities[key] = handle
        return handle

    @reported()
    def entity(self, name, *, kind, key=None):
        return self.add(Entity(name, key, kind=kind))

    @reported()
    def branch(self, name):
        # A branch can share immutable statements and their references.
        # Each handle, however, must send future writes to the new branch.
        other = Cosmos(name)
        other.refs = self.refs.copy()
        other.positions = self.positions.copy()
        other.statements = self.statements.copy()
        other.entities = {k: replace(e, _world=other) for k, e in self.entities.items()}
        return other

    def check_refs(self, question):
        # Equal spelling is insufficient. Require the exact reference held
        # by this world, including references shared by a genuine branch.
        for ref in (question.subject, question.value):
            if isinstance(ref, Ref) and self.refs.get(ref.key) is not ref:
                raise ValueError("Reference outside this world")

    @reported(
        lambda row: (
            f"side={row.side} premises={len(row.requires)} edit={row.target is not None}"
        )
    )
    def relate(
        self,
        subject,
        relation,
        value,
        *,
        key=None,
        origin=None,
        start=0,
        stop=None,
        side="+",
        target=None,
        requires=(),
        assumptions=(),
    ):
        """Only one insertion path for typed and generic operations.

        Target links always point to an existing assertion by the same issuer
        about the same slot. Corrections can change the asserted value.
        """
        if (
            subject._world is not self
            or isinstance(value, Entity)
            and value._world is not self
        ):
            raise ValueError("Use handles from this world")
        atom = Atom(
            subject=subject.ref,
            relation=relation,
            value=value.ref if isinstance(value, Entity) else value,
        )
        if key is None:
            serial = len(self.statements) + 1
            while (
                f"local/{serial}" in self.statements
                or f"local/{serial}" in self.positions
            ):
                serial += 1
            key = f"local/{serial}"
        if key in self.statements or key in self.positions:
            raise ValueError("Duplicate statement ID")
        row = Statement(
            key=key,
            atom=atom,
            origin=origin if origin is not None else local(),
            start=start,
            stop=stop,
            side=side,
            target=target,
            requires=requires,
            assumptions=assumptions,
        )
        for term in (atom, *row.requires):
            self.check_refs(term)
        if target is not None:
            old = self.statements.get(target)
            # World edits, entity reports and withdrawals all enter here.
            if isinstance(old, Instruction):
                raise ValueError(
                    "Use instruct(..., supersedes=...) to replace an instruction"
                )
            if (
                old is None
                or old.origin.author != row.origin.author
                or old.origin.issued > row.origin.issued
                or (old.atom.subject, old.atom.relation)
                != (atom.subject, atom.relation)
                or (side == "withdraw" and atom != old.atom)
            ):
                raise ValueError("Invalid correction target")
        self.statements[key] = row
        return row

    @reported()
    def withdraw(self, target, *, key, origin, start=_UNSET, stop=_UNSET):
        # The target determines what is withdrawn. The caller may limit
        # *when* the withdrawal applies. Omission inherits each boundary
        # independently, while an explicit stop=None means open-ended.
        old = self.statements[target]
        return self.relate(
            self.entities[old.atom.subject.key],
            old.atom.relation,
            old.atom.value,
            key=key,
            origin=origin,
            start=old.start if start is _UNSET else start,
            stop=old.stop if stop is _UNSET else stop,
            side="withdraw",
            target=target,
        )

    @reported()
    def position(self, event: Position):
        self.check_refs(event.topic)
        if self.refs.get(event.holder.key) is not event.holder:
            raise ValueError("Unknown holder")
        if event.key in self.statements or event.key in self.positions:
            raise ValueError("Duplicate event ID")
        for target in event.targets:
            prior = self.positions.get(target)
            if (
                prior is None
                or prior.effect == "publication"
                or (prior.holder, prior.topic, prior.audience)
                != (event.holder, event.topic, event.audience)
            ):
                raise ValueError("Wrong confirmation stream")
        self.positions[event.key] = event
