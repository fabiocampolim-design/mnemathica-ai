# Using Mnemathica AI

The class you work with is `WorldModel`. You can create a separate world
for each situation you want to study. Each one holds its own evidence.

Start with a small question. Jo is catching a ferry. The timetable
changed twice. What departure time could she have relied on yesterday?
Which notice supports the answer?

If you want the ideas first, read the [philosophy manual](philosophy.md).
If an agent will use the library, see [Agent Skill and MCP](agent.md).

## Get started

From the directory containing `pyproject.toml`, use a clean Python 3.14
environment. These commands assume a Unix shell and a Python installation
with `venv` and `pip`.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python
```

With `uv` you can instead use `uv venv --python 3.14 .venv` and
`uv pip install --python .venv/bin/python .`. Building the package needs
setuptools. The installed core runs with the standard library alone.

Run the Python examples below in order in the same interpreter. They use
invented data. You will see brief diagnostics on the standard error stream.
Your own printed results go to standard output.

## 1. Bring the whole history

Give each notice its own permanent ID. Keep the voyage key stable.
Day 0 means the first day of our story. The desk issues notice A on day
0, B on day 1 and C on day 2. Jo receives C one day after the crew.

```python
from mnemathica import WorldModel, local

# These are stipulated deliveries for an example. Each source identifies
# one particular edition of the notice.
a = local("desk", "board@1", day=0, readers=["Jo", "crew"])
b = local("desk", "board@2", day=1, readers=["Jo", "crew"])
c = local("desk", "board@3", day=2, readers={"Jo": 3, "crew": 2})

trip = {"subject": "morning-trip", "property": "departure"}
events = [
    # The incoming order does not matter. The target links tell the story.
    {**trip, "id": "C", "value": "13:00", "kind": "correction",
     "target": "B", "origin": c},
    {**trip, "id": "A", "value": "09:00", "origin": a},
    {**trip, "id": "B", "value": "11:00", "kind": "correction",
     "target": "A", "origin": b},
]
world = WorldModel.from_events(events)
```

Load before filtering. If B refers to A, the author needs A in the
history. Jo can still have a narrower view. An invalid batch raises an
error and returns no world. Keep your existing world until loading succeeds.

## 2. Ask as Jo

```python
# We own this entire invented history. For real data choose an explicit
# set of allowed IDs when the reader may see only part of the evidence.
jo = world.view(allow="snapshot", reader="Jo", day=2, strict=True)
crew = world.view(allow="snapshot", reader="crew", day=2, strict=True)

then = jo.lookup("morning-trip", "departure")
print(then)
assert then == {"status": "supported", "value": "11:00", "evidence": ["B"]}
assert crew.lookup("morning-trip", "departure")["value"] == "13:00"
```

Jo and the crew have different evidence for the same day. A receipt
only says when a report became available to a reader. The caller also
has to grant access. Here `"snapshot"` includes every current statement.
A view stays fixed even when you add more records.

To revisit day 2 with Jo's later knowledge, move the knowledge cutoff.
To reproduce an old archive, also set the archive cutoff.

```python
later = world.view(allow="snapshot", reader="Jo", day=2, known=3, strict=True)
old_log = world.view(allow="snapshot", reader="Jo", day=2, known=3, archive=2)
assert later.lookup("morning-trip", "departure")["value"] == "13:00"
assert old_log.lookup("morning-trip", "departure")["value"] == "11:00"
```

`day` chooses the time the claim concerns. `known` defaults to that day.
`archive` defaults to the full supplied archive. A receipt logged on day
3 cannot appear in day 2's archive.

## 3. Check the explanation

```python
voyage = world["morning-trip"]
question = voyage.ask("departure", single=True)
answer = later.ask(question)
print(later.history(question))
print(later.explain(answer))
assert [row.key for row in answer.history] == ["A", "B", "C"]
assert [row.key for row in answer.evidence] == ["C"]
```

History shows what the selected reader could see, including older
versions. Evidence lists the records actually used in proofs. Here C
supports the answer. Use the same view to request its explanation.

To see why a missing link matters, grant only B and C.

```python
limited = world.view(allow={"B", "C"}, reader="Jo", day=3, strict=True)
assert limited.lookup("morning-trip", "departure") == {
    "status": "incomplete", "evidence": []
}
```

`strict=True` checks even the ancestors of a suppressed correction.
The compatibility default, `strict=False`, can return C here. Choose
the standard before you compare results. Neither choice fetches hidden
documents. A visible record may itself mention a restricted ID. Review
links and quotations before releasing detailed Python explanations.

## 4. Read the value before making a decision

| Status | How to read it |
|---|---|
| `supported` | Read `value`. A supported `"no"` means no. |
| `opposed` | Read `opposed`. A denial alone gives no replacement value. |
| `conflict` | Inspect the competing values or the direct dispute. |
| `mixed` | Support and opposition concern different values. |
| `unknown` | No applicable evidence answered the question. |
| `incomplete` | A gap or unresolved inference prevents an answer. |
| `withheld` | The result cannot be released. |

An empty evidence list never authorizes a default decision. With
`explain=False` the list is omitted entirely. A caller that needs
multiple values should use `view.ask(item.ask("passenger"))` and inspect
the full answer.

## 5. Try a change without rewriting yesterday

```python
# Explore a possible withdrawal of C, active for one day only.
trial = world.branch("one-day withdrawal")
trial.withdraw("C", key="D", start=3, stop=4,
               origin=local("desk", "board@4", day=3, reader="Jo"))
for day, expected in [(3, "11:00"), (4, "13:00")]:
    view = trial.view(allow="snapshot", reader="Jo", day=day, strict=True)
    assert view.lookup("morning-trip", "departure")["value"] == expected
assert later.lookup("morning-trip", "departure")["value"] == "13:00"
```

The end day is outside the interval. Withdrawing C reveals B again.
The original world is unchanged. An independent witness can disagree
with the desk. Record that as another fact without a target. The time
of issue alone gives neither source priority.

What if the desk cancels the withdrawal on day 3? The one o'clock
notice becomes effective again immediately. The earlier nine o'clock
notice stays in history. Only C supports the answer.

```python
# E cancels D. Its dates default to the same one-day interval.
trial.withdraw("D", key="E", origin=local("desk", "board@5", day=3, reader="Jo"))
restored = trial.view(allow="snapshot", reader="Jo", day=3, strict=True)
assert restored.lookup("morning-trip", "departure") == {
    "status": "supported", "value": "13:00", "evidence": ["C"]
}
assert restored.history(question).withdrawn == {"D"}
```

## 6. Record a change of instructions

```python
orders = WorldModel()
team = orders.get_or_create("crew", kind="team")
orders.instruct(team, "boarding", "wait", key="first")
orders.instruct(team, "boarding", "begin", key="next", supersedes="first",
                origin=local(day=2))
today = orders.view(allow="snapshot", day=2)
assert today.lookup("crew", "boarding")["value"] == "begin"
```

Only an explicit replacement in the same scope from the same issuer
retires the old direction. Keep reports about orders in a separate
property. The example records testimony about an instruction. The
caller still decides whether anyone may act.

## When something goes wrong

- **Unknown when you expected an answer.** Check the exact key, property,
  allowed IDs, receipt reader and all three dates. `caller` and `Jo` differ.
- **Incomplete.** Inspect `answer.limits` with permission. Check predecessor
  visibility, uncertain delivery and circular rules. Preserve the gap if
  the source is missing.
- **Invalid input.** `EventError.index` counts from zero. Look at `field`,
  `code` and `hint`. Preserve existing IDs when correcting an input mistake.
- **Two supported times.** Decide whether there is a documented correction.
  Keep independent evidence separate. Do not guess who outranks whom.
- **Need to return tomorrow.** Retain reviewed input events in a location
  you control. Rebuild from those inputs. Closing the process loses its
  in-memory state. There is no automatic archive.

See the [reference](reference.md) for real receipts, assumptions,
classification, counts, positions and the limits of the reasoning rules.
