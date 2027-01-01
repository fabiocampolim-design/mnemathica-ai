# Verify a local copy

The checked platform was CPython 3.14.4 on Linux. Run from the directory
containing `pyproject.toml`. No model, data download, credential or
external service is needed to run the tests. Building a wheel and installing
the optional SDK require the dependencies to be available locally for
an offline run.

## Core checks

```sh
python3.14 -E -B -S -m unittest discover -s tests -v
```

This ignores Python environment variables, skips site packages and
avoids bytecode files. Expect 27 passing test methods and two skipped
protocol tests. One of the methods exercises all 96 combinations of the
[acceptance panel](../tests/test_replay.py). Standard error includes
operation diagnostics. Failed assertions cause a nonzero exit.

The [restoration tests](../tests/test_restoration.py) cover all 6, 24
and 120 input orders of the three stages in both reader modes. They
also vary the number of editions from one to eight and the depth of
nested withdrawals from zero to ten. A separate recursive calculation
checks all 154 trees of up to five withdrawals rooted at one final
correction. These are bounded checks of specific histories.

## Test the installed package

Here is a Unix example using `uv` and a populated local cache. Choose
a new empty temporary directory. The commands build both distributions,
install into two fresh environments and use isolated mode to prevent the
checkout from masking a missing package file.

```sh
work=$(mktemp -d)
uv build --offline --no-config --python python3.14 --out-dir "$work/dist" .
wheel=$(find "$work/dist" -name '*.whl')
uv venv --offline --no-config --python python3.14 "$work/core"
uv pip install --offline --no-config --python "$work/core/bin/python" "$wheel"
"$work/core/bin/python" -IB -m unittest discover -s tests -v
uv venv --offline --no-config --python python3.14 "$work/server"
uv pip install --offline --no-config --python "$work/server/bin/python" "${wheel}[mcp]"
"$work/server/bin/python" -IB -m unittest discover -s tests -v
```

Expect one distribution in the core environment. The server environment
adds the MCP SDK and its dependencies. Expect 29 passing test methods
there with no skips. The tests check the public `WorldModel` class and
the server identity. One protocol test reads the bundled skill, submits
its example over stdio and checks the answer, selected history, rejected
batches, redaction, size limits and a second empty process. The other
appends three events, then one and one, checking each lookup and history
against fixed expectations and the Python reader in both modes.
Both use isolated local processes with no agent configuration.

## Check a release download

The [GitHub release](https://github.com/fabiocampolim-design/mnemathica-ai/releases/tag/v2.0.0a3)
includes a wheel, a source distribution, a standalone Agent Skill ZIP
and `SHA256SUMS`. Download these four files into the same folder.
On Linux, run `sha256sum --check SHA256SUMS` there. On macOS, use
`shasum -a 256 --check SHA256SUMS`. Expect three matches. GitHub also
generates source snapshots with different filenames and checksums.

The checksums tell you whether the downloads match the supplied list.
The tests above check the software on synthetic examples. They do not
predict how an agent will perform on a particular task.
