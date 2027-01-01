"""Small, finite claims for a trusted author. Every answer uses the reader's view."""

import json
from dataclasses import dataclass

from . import Atom, Entity, Origin, Position, Question, Ref, Statement
from .model import reported


class UncertainClassification(ValueError):
    """This view lacks a complete, unopposed set of class links."""


class Publication(Position):
    # The base runtime filters by release, audience and archive. A separate
    # publication per recipient keeps another person's receipt out of history.
    origin: Origin


@dataclass(frozen=True)
class Every:
    """One topic for both a published opinion and an evidence check.

    The author supplies a public, fixed roster for this version of the draft.
    Completeness is a separate, dated assertion that a reader can lack.
    """

    topic: Atom
    items: tuple[Entity, ...]
    category: Ref
    relation: str
    scope: Statement
    links: frozenset[str]


@dataclass(frozen=True)
class Assessment:
    balance: str
    evidence: tuple[Statement, ...]
    routes: dict
    group: object | None = None


class ClaimAuthor:
    """Helpers for a finite roster whose membership can itself be questioned."""

    def support(self, item, relation, **source):
        """Affirm a binary property. Omit the report entirely if unknown."""
        return self.relate(item, relation, "yes", side="+", **source)

    def oppose(self, item, relation, **source):
        """Deny the very same proposition that support() would affirm."""
        return self.relate(item, relation, "yes", side="-", **source)

    @reported(lambda result: f"members={len(result.items)}")
    def every(self, draft, items, category, relation, *, links, complete, origin, key):
        """The closure declaration covers both the roster and its class links."""
        items = tuple(items)
        links = frozenset(links)
        if (
            type(complete) is not bool
            or not items
            or len({i.ref for i in items}) != len(items)
        ):
            raise ValueError("Supply distinct items and an explicit completeness flag")
        if any(e._world is not self.cosmos for e in (*items, draft, category)):
            raise ValueError("Use handles from this world")
        if not links or not links.issubset(self.cosmos.statements):
            raise ValueError("Supply the classification record IDs")
        # The runtime already understands atomic topics. Encode the fixed
        # roster and predicate unambiguously, independent of list order.
        name = json.dumps(["every", sorted(i.key for i in items), relation])
        topic = Atom(subject=draft.ref, relation=name, value=category.ref)
        scope = self.relate(
            draft,
            "complete_roster",
            "yes" if complete else "no",
            key=key,
            origin=origin,
        )
        return Every(topic, items, category.ref, relation, scope, links)

    @reported()
    def publish(self, holder, claim, stance, *, key, origin):
        """Record a publication with one dated receipt, never an implicit belief."""
        if holder.ref.key != origin.author or len(origin.receipts) != 1:
            raise ValueError("Supply the holder's origin with one recipient")
        receipt = origin.receipts[0]
        if (
            receipt.kind == "scheduled"
            or receipt.day is None
            or receipt.latest is not None
        ):
            raise ValueError("This helper needs an exact delivery")
        event = Publication(
            key=key,
            holder=holder.ref,
            topic=claim.topic,
            audience=receipt.reader,
            stance=stance,
            cause=origin.source,
            start=origin.issued,
            released=receipt.day,
            recorded=max(origin.recorded, receipt.recorded, receipt.day),
            origin=origin,
        )
        self.cosmos.position(event)
        return event


class ClaimReader:
    @reported(lambda result: f"balance={result.balance}")
    def evaluate(self, claim: Every):
        """Check the declared domain before reducing its member answers."""
        scope = self.ask(
            Question(
                subject=claim.scope.atom.subject,
                relation="complete_roster",
                single=True,
            )
        )
        if scope.context is None:
            raise PermissionError("This check includes classification explanations")
        # Absence of an authorized closure record is not proof of completeness.
        visible = {row.key: row for row in scope.evidence}
        if (
            scope.balance != "for"
            or claim.scope.atom.value != "yes"
            or claim.scope.key not in visible
        ):
            return Assessment("incomplete", (), {})
        evidence = {claim.scope.key: visible[claim.scope.key]}
        routes = {}
        members = []
        for item in claim.items:
            try:
                classes, records = self._classifications(item)
            except UncertainClassification:
                return Assessment("incomplete", (), {})
            if not classes:
                return Assessment("incomplete", (), {})
            evidence.update(records)
            if claim.category in classes:
                members.append(item)
                routes[item.ref] = classes[claim.category]
        # A hidden, revised or unexpected link invalidates this version's
        # scope. Do not expose the absent IDs or silently shrink the roster.
        # The same number of links would be insufficient. A corrected link
        # might silently substitute a different member in the original claim.
        if not members or evidence.keys() - {claim.scope.key} != claim.links:
            return Assessment("incomplete", (), {})
        group = self.check_group(members, claim.relation, "yes")
        for answer in group.answers.values():
            evidence.update((row.key, row) for row in answer.evidence)
        return Assessment(group.every, tuple(evidence.values()), routes, group)
