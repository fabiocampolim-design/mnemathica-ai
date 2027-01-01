"""Plain Python helpers for building and exploring in-memory worlds.

The core owns the evidence, grants, filtering and reasoning. Only the view
objects returned by these methods are intended for display.
"""

from collections import defaultdict
from dataclasses import dataclass
from html import escape
from weakref import WeakValueDictionary

from . import Answer, Cosmos, Entity, Focus, Question, Ref, Runtime, local
from .claims import ClaimAuthor, ClaimReader, Every, UncertainClassification
from .model import reported
from .runtime import answer_status, available


def label(value):
    return value.key if isinstance(value, Ref) else str(value)


@dataclass(frozen=True)
class Table:
    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]

    def __repr__(self):
        if not self.rows:
            return self.title
        lines = (self.columns, *self.rows)
        widths = [max(map(len, column)) for column in zip(*lines, strict=True)]
        output = [self.title]
        for row in lines:
            cells = (cell.ljust(width) for cell, width in zip(row, widths, strict=True))
            output.append("  ".join(cells).rstrip())
        return "\n".join(output)

    def _repr_html_(self):
        # Source text, labels and quotes are data, even in a trusted notebook.
        def line(tag, cells):
            return (
                "<tr>"
                + "".join(
                    f'<{tag} style="text-align:left;padding:6px 12px;overflow-wrap:anywhere">'
                    f"{escape(cell)}</{tag}>"
                    for cell in cells
                )
                + "</tr>"
            )

        return (
            '<div style="border-left:3px solid #168578;padding:4px 12px;margin:6px 0">'
            f"<strong>{escape(self.title)}</strong>"
            '<table style="margin:6px 0 0"><thead>'
            + line("th", self.columns)
            + "</thead><tbody>"
            + "".join(line("td", row) for row in self.rows)
            + "</tbody></table></div>"
        )


class Reading(Answer):
    """An ordinary Answer with compact text and optional HTML display."""

    def _title(self, text):
        # Use the context released with this answer. A result-only grant
        # must not reveal even the name of a hypothetical world.
        return f"{text} · world {self.context.world}" if self.context else text

    def shared_sources(self):
        """Which source locators recur across numbered explanation paths?"""
        if self.context is None:
            raise PermissionError("No explanation available in this session")
        if self.balance == "incomplete":
            raise ValueError("Cannot compare incomplete paths")
        sources = {row.key: row.origin.source for row in self.evidence}
        routes = defaultdict(list)
        for number, path in enumerate(self.paths, 1):
            # A single argument might itself cite a document more than once.
            for source in dict.fromkeys(sources[key] for key in path.sources):
                routes[source].append(number)
        return {s: tuple(ids) for s, ids in routes.items() if len(ids) > 1}

    @reported()
    def one(self) -> Ref | str:
        """Return a single supported value without picking a side in a dispute."""
        if self.balance != "for" or len(self.values) != 1:
            raise ValueError(
                f"Expected one unopposed value, got {self.balance!r} "
                f"with {len(self.values)} supported values"
            )
        return self.values[0]

    def summary(self):
        rows = tuple(
            (side, label(value), value.kind if isinstance(value, Ref) else "literal")
            for side, values in (("Support", self.values), ("Opposition", self.opposed))
            for value in values
        )
        names = {
            "for": "Supported",
            "against": "Opposed",
            "neither": "No evidence in this view",
            "both": "Disputed",
            "mixed": "Mixed",
            "withheld": "Withheld",
            "incomplete": "Incomplete",
        }
        title = names[self.balance]
        if self.context:
            q = self.context.question
            title = f"{q.subject.key} · {q.relation} · {title}"
        return Table(self._title(title), ("Evidence", "Value", "Kind"), rows)

    def __repr__(self):
        return repr(self.summary())

    def _repr_html_(self):
        return self.summary()._repr_html_()


@dataclass(frozen=True)
class Group:
    """Evidence for 'every' and 'at least one' over the supplied roster only."""

    every: str
    some: str
    answers: dict[Ref, Reading]


class World(ClaimAuthor):
    """Authoring workspace around a new or existing Cosmos."""

    def __init__(self, cosmos=None):
        self.cosmos = Cosmos() if cosmos is None else cosmos

    def __getitem__(self, key):
        return self.cosmos.entities[key]

    def add(self, entity):
        return self.cosmos.add(entity)

    def entity(self, name, *, kind, key=None):
        return self.cosmos.entity(name, kind=kind, key=key)

    def relate(self, subject, relation, value, **options):
        return self.cosmos.relate(subject, relation, value, **options)

    def branch(self, name):
        return World(self.cosmos.branch(name))

    @reported()
    def correct(self, target, value, *, key=None, origin=None):
        """Revise one assertion in this world, retaining its scope and polarity."""
        old = self.cosmos.statements[target]
        if old.requires or old.side == "withdraw":
            raise ValueError("Only a direct assertion has a value to correct")
        return self.relate(
            self[old.atom.subject.key],
            old.atom.relation,
            value,
            key=key,
            target=target,
            origin=origin,
            start=old.start,
            stop=old.stop,
            side=old.side,
            assumptions=old.assumptions,
        )

    def withdraw(self, target, *, key, origin=None):
        """Retract a statement without deleting its history."""
        return self.cosmos.withdraw(
            target, key=key, origin=local() if origin is None else origin
        )

    @reported(lambda view: f"explain={view._runtime.explain}")
    def scratch_session(
        self,
        *,
        allow,
        positions=frozenset(),
        reader="caller",
        day=0,
        known=None,
        archive=None,
        explain=True,
        assumptions=(),
    ):
        """Authorize local answers for an explicit set of statement IDs or 'snapshot'.

        Snapshot means all current statements. A position needs an explicit
        event ID. No resource callbacks or execution authority are provided.
        """
        if allow == "snapshot":
            allow = set(self.cosmos.statements)
        elif not isinstance(allow, (set, frozenset)):
            raise TypeError("Use a set of statement IDs or 'snapshot'")
        if allow.difference(self.cosmos.statements, self.cosmos.positions):
            raise ValueError("Unknown statement or position ID in the requested scope")
        if not isinstance(positions, (set, frozenset)) or not positions.issubset(
            self.cosmos.positions
        ):
            raise ValueError("Use a set of explicit position IDs")
        focus = Focus(
            reader=reader,
            day=day,
            known=day if known is None else known,
            archive=archive,
        )
        rt = Runtime(
            self.cosmos,
            reader,
            allowed=allow | positions,
            disclose=True,
            explain=explain,
            assumptions=assumptions,
        )
        return Session(rt, focus)


class Session(ClaimReader):
    """Keep one reader, time and grant together. Handles remain with the author."""

    def __init__(self, runtime, focus):
        self._runtime = runtime
        self._focus = focus
        # An explanation is valid only for a live answer from this session.
        # Weak references let the caller release answers without a hidden log.
        self._issued = WeakValueDictionary()

    @reported(answer_status)
    def ask(self, question: Question) -> Reading:
        rt = self._runtime
        answer = Reading(**vars(rt.query(rt.world, self._focus, question)))
        # Only recognize this session's live answers. Do not keep a log.
        self._issued[id(answer)] = answer
        return answer

    def position(self, holder, topic):
        """What has this person shared or confirmed for this particular reader?"""
        if isinstance(topic, Every):
            topic = topic.topic
        return self._runtime.position(
            self._runtime.world, self._focus, holder.ref, topic
        )

    @reported(lambda result: f"categories={len(result)}")
    def classifications(self, item):
        """Trace positive is_a and subclass_of links in this view only.

        Kinds label handles. Membership needs a statement so it can be dated,
        corrected and explained. This small example requires positive links.
        """
        return self._classifications(item)[0]

    def _classifications(self, item):
        routes = defaultdict(list)
        evidence = {}

        def follow(subject, relation, prefix, visited):
            # Follow one membership edge, then only subclass edges. This
            # finds classification paths without transferring properties
            # such as an individual member's location to an entire class.
            result = self.ask(Question(subject=subject, relation=relation))
            if result.context is None:
                raise PermissionError("Classification paths require explanations")
            if result.opposed or result.balance == "incomplete":
                raise UncertainClassification(
                    "Need complete, positive classification links"
                )
            evidence.update((row.key, row) for row in result.evidence)
            for path in result.paths:
                category = path.conclusion.value
                if not isinstance(category, Ref):
                    raise TypeError("A classification needs a category reference")
                if category in visited:
                    continue
                route = prefix + path.sources
                routes[category].append(route)
                follow(category, "subclass_of", route, visited | {category})

        follow(item.ref, "is_a", (), set())
        return {category: tuple(paths) for category, paths in routes.items()}, evidence

    @reported(
        lambda result: (
            f"every={result.every} some={result.some} members={len(result.answers)}"
        )
    )
    def check_group(self, items, relation, value):
        """Ask a fixed question of each member of a known, nonempty group."""
        if value is None:
            raise ValueError("Supply the value to test")
        answers = {item.ref: self.ask(item.ask(relation, value)) for item in items}
        if not answers:
            raise ValueError("Supply at least one member")
        if any(row.balance in {"incomplete", "withheld"} for row in answers.values()):
            return Group("incomplete", "incomplete", answers)

        # Support and opposition are independent. A single counterexample
        # opposes 'every'. Opposing 'some' requires opposing every member.
        yes = [bool(row.values) for row in answers.values()]
        no = [bool(row.opposed) for row in answers.values()]

        def balance(support, opposition):
            if support:
                return "both" if opposition else "for"
            return "against" if opposition else "neither"

        return Group(balance(all(yes), any(no)), balance(any(yes), all(no)), answers)

    @reported(lambda result: f"records={len(result.rows)}")
    def history(self, question: Question) -> Table:
        """Show the selected evidence, including earlier values and withdrawals."""
        answer = self.ask(question)
        if answer.context is None:
            raise PermissionError("No history available in this session")
        rows = []
        for row in answer.history:
            receipt = row.origin.receipts[0]
            when = "unknown" if receipt.day is None else str(receipt.day)
            if receipt.latest is not None:
                when += f"–{receipt.latest}"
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
                )
            )
        return Table(
            answer._title(f"Evidence for {self._focus.reader} · {question.relation}"),
            (
                "Record",
                "Side",
                "Claim",
                "Value",
                "Target",
                "Author",
                "Available",
                "Receipt logged",
            ),
            tuple(rows),
        )

    @reported(lambda result: f"rows={len(result.rows)}")
    def explain(self, answer):
        """Trace each route to the exact selected statements and assumptions."""
        if (
            self._issued.get(id(answer)) is not answer
            or not self._runtime.explain
            or not self._runtime.disclose
            or answer.context is None
        ):
            raise PermissionError("No explanation available in this session")
        rows = []
        sources = {row.key: row for row in answer.evidence}
        for i, path in enumerate(answer.paths, 1):
            for key in path.sources:
                row = sources[key]
                origin = row.origin
                rows.append(
                    (
                        f"{i} {path.side}",
                        key,
                        f"{row.atom.relation} → {label(row.atom.value)}",
                        origin.author,
                        origin.kind,
                        origin.source,
                        ", ".join(row.assumptions) or "—",
                    )
                )
        if answer.limits:
            title = "Incomplete · " + ", ".join(answer.limits)
        elif not rows:
            title = "No active justification in this view"
        else:
            count = len(answer.paths)
            title = f"{answer.context.question.relation} · {count} reasoning " + (
                "path" if count == 1 else "paths"
            )
        return Table(
            answer._title(title),
            ("Path", "Record", "Claim", "Author", "Basis", "Source", "Assumptions"),
            tuple(rows),
        )

    def _neighborhood(self, entity, *, links_only):
        """One hop, including inbound links. Never scan the author's raw graph."""
        rt = self._runtime
        if not rt.disclose or not rt.explain or rt.reader != self._focus.reader:
            raise PermissionError("No exploration grant in this session")
        ref = entity.ref if isinstance(entity, Entity) else entity
        if not isinstance(ref, Ref) or rt.world.refs.get(ref.key) is not ref:
            raise ValueError("Choose an entity in this world")
        # Project by authorization AND availability before discovering slots.
        # Query those slots normally to honor corrections and dependencies.
        slots = {
            (row.atom.subject, row.atom.relation)
            for row in rt.rows
            if available(row, self._focus) is not None
            and (row.atom.subject == ref or row.atom.value == ref)
        }
        rows = defaultdict(list)
        incomplete = False
        for subject, relation in sorted(slots, key=lambda pair: (pair[0].key, pair[1])):
            answer = self.ask(Question(subject=subject, relation=relation))
            if answer.balance == "incomplete":
                incomplete = True
            for side, values in (("+", answer.values), ("−", answer.opposed)):
                for value in values:
                    if subject != ref and value != ref:
                        continue
                    if links_only and not isinstance(value, Ref):
                        continue
                    direction = "→" if subject == ref else "←"
                    neighbor = value if subject == ref else subject
                    rows[direction, relation, side].append(label(neighbor))
        title = "Visible links" if links_only else "Visible relationships and values"
        # No identity, name or hidden count is revealed by an empty result.
        if not rows:
            title = (
                "No active links in this view"
                if links_only
                else "No active values in this view"
            )
        else:
            title += " · " + ref.key
        if incomplete:
            title += " · Incomplete evidence"
        return Table(
            title,
            ("Direction", "Relation", "Side", "Value or entity"),
            tuple((*k, ", ".join(values)) for k, values in sorted(rows.items())),
        )

    @reported(lambda result: f"rows={len(result.rows)}")
    def describe(self, entity):
        return self._neighborhood(entity, links_only=False)

    @reported(lambda result: f"rows={len(result.rows)}")
    def explore(self, entity):
        return self._neighborhood(entity, links_only=True)
