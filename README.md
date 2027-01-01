# Mnemathica AI

*The mathematics of memory.*

**Deterministic knowledge and evidence reasoning for AI agents.**

Give a `WorldModel` a history of reports, corrections and withdrawals.
Ask what a particular reader could have known at a given time.
Trace the answer back to the records that support it.

## A correction at the pier

The first notice says the pier is open. A second notice corrects the
first. They reach us out of order. Which one supports the answer?

```python
from mnemathica import WorldModel

world = WorldModel.from_events([
    {"id": "B", "subject": "pier", "property": "open",
     "kind": "correction", "target": "A", "value": "no"},
    {"id": "A", "subject": "pier", "property": "open", "value": "yes"},
])
view = world.view(allow="snapshot", strict=True)
print(view.lookup("pier", "open"))
# {'status': 'supported', 'value': 'no', 'evidence': ['B']}
```

The explicit correction makes B the source of the answer. Both notices
remain in history. An independent witness can still disagree.

## Try the Python 3.14 preview

Download the wheel from the [2.0.0a3 release](https://github.com/fabiocampolim-design/mnemathica-ai/releases/tag/v2.0.0a3).
In a fresh Python 3.14 environment, run this command from the download folder.

```sh
python -m pip install ./mnemathica-2.0.0a3-py3-none-any.whl
```

From a source checkout, use `python -m pip install .` instead.
The library uses only the standard library. Each world lives in memory.
Keep the original evidence if you need to reconstruct it later.

For the optional local MCP server, install `python -m pip install ".[mcp]"`
from the source directory in a separate environment. The
[agent guide](docs/agent.md) explains how to connect one client.
Nothing starts automatically.

## Documentation

- [User manual](docs/user-manual.md) for the first example and everyday questions
- [Philosophy manual](docs/philosophy.md) for identity, testimony, time and disagreement
- [Python and event reference](docs/reference.md) for the exact contracts
- [Agent Skill and MCP setup](docs/agent.md) for the optional local tools
- [Verification](docs/verification.md) for offline checks
- [Changelog](CHANGELOG.md) for the correction and withdrawal fix

This is a research preview. Use synthetic examples first. The authoring
process is trusted. Give a server only records that its sole client may
inspect in full. No answer grants permission to act.

## License

The original Mnemathica AI library, MCP server, Agent Skill, tests,
examples and manuals are available under the [Apache License 2.0](LICENSE).
You can use them in commercial products. If you distribute copies or
modified versions, follow the notice requirements in section 4.

Third-party software retains its own terms. See section 6 for the limits
on use of names and trademarks.
