# Python and event reference

Start with the [walkthrough](user-manual.md). This page gives the exact
choices behind those examples.

## Loading a history

`WorldModel.from_events(events)` accepts an iterable of dictionaries and
returns a new world. The loader knows nothing about the later question or
reader. You can ask many questions about one history. An empty list is valid.

| Field | Meaning |
|---|---|
| `id` | Required unique nonblank text for this event. |
| `subject` | Required exact key for one object. Each key gets one handle of kind `Entity`. |
| `property` | Required nonblank relation name. |
| `value` | Nonblank text. Omit on withdrawals to copy the target literal. |
| `kind` | One of the five operations below. Defaults to `fact`. |
| `target` | Earlier factual ID for a correction or withdrawal. |
| `supersedes` | Earlier instruction ID when replacing a direction. |
| `start`, `stop` | Nonnegative integer days. First day included and first day excluded. A null end is open. |
| `origin` | An `Origin` or its named fields. Omission stipulates day 0 for `caller`, using the ID as source. |

Extra fields are rejected. Days exclude booleans. Keep source revisions
distinct, for example `notice@2` and `notice@3`. Use a fresh subject key if
the object itself changes identity. Reusing a subject across editions
lets you study its history. A source locator never triggers a read.

| Kind | What happens |
|---|---|
| `fact` | Assert a literal, applicable from day 0 unless specified. |
| `opposition` | Dispute that literal, with the same date rules. |
| `correction` | Replace a direct assertion's value. Inherit its subject, property, interval and polarity. |
| `withdraw` | Cancel one factual record. Inherit each omitted date independently. An explicit null end removes the end boundary. |
| `instruction` | Give a direction. Start defaults to issue. The start cannot precede issue or the predecessor's start. Instructions have no end date. |

Use the same subject, property and issuer on both ends of a link.
The successor cannot be issued earlier. A withdrawal may cancel another
withdrawal. An instruction can only replace an instruction. Keep
directions and reports about directions in separate properties.

### Corrections and withdrawals

Consider only records visible to the reader at the selected dates.
A withdrawal takes effect if it is available and no effective withdrawal
cancels it. If two withdrawals address one record, canceling one leaves
the other in force.

For a complete, certain sequence of same-scope direct corrections, take
the latest edition that survives withdrawal of one or more final editions.
When the sole withdrawal is canceled, the same value and proof return
as before the withdrawal, provided the rest of the evidence is unchanged.
The two extra events remain in history. Neither supplies a new proof.

This rule gives no priority to competing corrections. An effective
withdrawal in the middle of a chain with a surviving later correction
leaves a break. These cases, changes of scope and partial chains keep
the earlier reverse scan. It considers a record only if a later effective
edit has not suppressed it. Strict mode also checks predecessor gaps
before any suppression. The original low-level `Runtime` keeps its
historical behavior.

### Loading order and errors

Input order is irrelevant. The loader checks the graph and inserts
predecessors first. Independent reports can conflict or agree. Neither
their input order nor their timestamps pick a winner. A duplicate ID,
missing predecessor, cycle, mismatched scope or invalid date rejects
the history. `EventError` extends `ValueError` and supplies `index`, `field`,
`code` and `hint`. The index is the zero-based position in the submitted
sequence. An invalid outer container raises `TypeError`.

## Real testimony

`local` is a convenience for stipulated examples. For testimony supply
an issuer, a source, the issue day, the day entered into the archive,
and each recipient's delivery evidence. This example represents an
invented report with a later receipt entry.

```python
from mnemathica import Origin, Receipt, WorldModel

delivery = Receipt(reader="Jo", day=2, recorded=4, source="log@4")
origin = Origin(author="desk", source="board@2", issued=1, recorded=1,
                receipts=(delivery,), kind="report")
record = {"id": "n2", "subject": "pier", "property": "open",
          "value": "no", "origin": origin.model_dump(mode="json")}
world = WorldModel.from_events([record])
view = world.view(allow={"n2"}, reader="Jo", day=2, archive=4)
assert view.lookup("pier", "open")["value"] == "no"
```

- An origin can be a `report`, `observation`, `reconstruction` or
  `stipulation`. An optional `quote` holds source text. The source
  and any quotation must be safe for the explanation recipient.
- Receipts can be `observed`, `stipulated`, `scheduled`, `unknown` or
  `reconstructed`. A schedule does not establish delivery. Use a null
  `day` for an unknown delivery. A reconstruction can include `latest`,
  the last possible delivery day, inclusive. An empty receipt list
  makes the event unavailable to everyone. At most one actual receipt
  per reader is supported.
- The event format accepts a JSON array of receipts. Direct record
  constructors take a tuple. A receipt cannot document actual delivery
  before issue. Dates of registration can differ for report and receipt.
- Use newly validated records at a trust boundary. The historical
  `model_copy(update=...)` helper permits unchecked updates.

## Views, answers and grants

`world.view` and `world.scratch_session` are the same operation. All
arguments are named. `allow` is required, either a set of IDs or
`"snapshot"` for all statements at creation. `positions` takes a set of
position IDs. Use separate explicit grants for positions. Defaults are
`reader="caller"`, `day=0`, `known=day`, `archive=None` for all recorded
entries, `explain=True`, no assumptions and `strict=False`.

`view.lookup(subject, property)` asks a single-valued question using
an exact key. It returns a dictionary. With explanations the `evidence`
list contains unique, lexically sorted proof IDs. A single supported
literal is in `value`. A reference instead carries `key` and `kind`.
Competing supported values appear under `values`, denials under `opposed`.
Their order has no priority. `withheld` gives only its status.

| Compact status | Full answer balance |
|---|---|
| `supported` | `for` |
| `opposed` | `against` |
| `conflict` | `both` |
| `mixed` | `mixed` |
| `unknown` | `neither` |
| `incomplete` | `incomplete` |
| `withheld` | `withheld` |

`view.ask(item.ask(relation, value))` tests an exact proposition. Omit
the value for a set of answers. Add `single=True` if two positive values
would conflict. `answer.one()` requires exactly one unopposed value.
`view.history(question)` and `view.explain(answer)` require explanations.
The latter requires the live answer from that same session.

The strict option checks all visible factual predecessor links, including
withdrawals and suppressed ancestors. An absent or uncertain predecessor
leaves the affected property and visible dependent rules incomplete.
Checks run after permission and time filtering. Independent properties
remain available. Missing instruction predecessors already cause
incompleteness in both modes. Only complete, linear corrections in
unchanged scope receive the final-version treatment. A fork does not
grant permission to pick a preferred successor.

## Going beyond the event format

Use `WorldModel()` for richer evidence. `get_or_create(name, kind=..., key=...)`
reuses only an exact identity. `entity` still requires a fresh key.
`relate` supports entity objects, literals, assumptions and ground rules.
`correct` inherits the original scope. `withdraw` can override dates.
`instruct` uses `supersedes`. `branch(name)` creates a separate authoring
workspace. Use the branch's handles when writing there.

```python
from mnemathica import Atom, WorldModel

w = WorldModel()
trip = w.get_or_create("morning")
w.relate(trip, "bus_waits", "yes", key="notice")
w.relate(trip, "bus_waits", "yes", key="objection", side="-")
premise = Atom(subject=trip.ref, relation="bus_waits", value="yes")
w.relate(trip, "transfer", "possible", key="rule", requires=(premise,),
         assumptions=("short walk",))
v = w.view(allow="snapshot", assumptions=("short walk",))
answer = v.ask(trip.ask("transfer", single=True))
assert answer.one() == "possible"
# The conclusion has a proof, but that proof uses disputed evidence.
assert v.explain(answer).path_disputes == (("D1",),)
assert v.reviewed_tally([trip], "transfer").counts == {}
```

- Rules require all positive premises. Each combination of proofs forms
  a path. A disputed premise can still contribute positive support.
  `explain(answer, single=...)` flags competing values on specified
  single-valued premise relations. `reviewed_tally` requires at least
  one qualifying path and retains unresolved members.
- `classifications` follows positive `is_a` and `subclass_of` links.
  `check_group` checks a fixed roster. `every` and `evaluate` require an
  explicit closure claim and matching classification evidence. `publish`
  records what a holder shared. `position` reads separately granted
  confirmation events for the selected audience.
- `mnemathica.histories.compare` uses the original low-level
  `Runtime` for an exact proposition with one eligible undated receipt.
  Alternative disclosure needs a separate grant. That evaluator predates
  current correction and instruction handling. Keep its results separate.
- The caller owns access control. Python handles are trusted objects.
  Decide whether the reader may receive results, histories, linked IDs,
  assumptions and source text before handing out an answer. The low-level
  `Runtime` defaults to withholding results. A `view` authorizes results.
- Small finite histories work best. Proof alternatives can multiply
  rapidly. Cycles can leave a question incomplete. There is no source
  ranking, general theorem prover, confidence score or automatic action.
