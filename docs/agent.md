# Use Mnemathica AI with an agent

The [mnemathica Agent Skill](../mnemathica/skills/mnemathica/SKILL.md)
teaches an agent when to ask a question, what evidence to send and how
to read an answer. The optional `mnemathica` MCP server performs three operations.
Use the pair only when the owner has authorized WorldModel for the task.

## Set up one client

1. Create a separate Python 3.14 environment. From the package directory,
   run `python3.14 -m venv .venv-agent` and
   `.venv-agent/bin/python -m pip install ".[mcp]"`. This installs the
   [MCP Python SDK](https://pypi.org/project/mcp/2.3.0/) and its dependencies,
   including Pydantic, in the agent environment. The core has no such dependency.
2. Configure the host to launch this environment's Python over standard
   input and output. Replace the example path with its absolute path.
   Hosts use different configuration files. The values below show one
   common shape.
3. Give the host the directory `mnemathica/skills/mnemathica/`
   as a local skill. It contains `SKILL.md` and is also included in the wheel.
   Enable it only in the intended workspace and only for permitted work.
   Installing the package changes no agent settings.

```json
{
  "mcpServers": {
    "mnemathica": {
      "command": "/absolute/path/to/.venv-agent/bin/python",
      "args": ["-I", "-B", "-m", "mnemathica.mcp_server"]
    }
  }
}
```

Each process starts empty and belongs to one trusted client. Use a fresh
process for a new task, owner or participant. Keep the operator's material,
answer keys, private logs and other participants' evidence outside it.
The server accepts no file paths for loading, starts no network listener
and has no provider credentials or execution tool. The host decides
what the process can access and what gets logged.

## Check the connection

List the [MCP tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools).
Expect exactly the following three.

| Tool | What it does |
|---|---|
| `record_events` | Append one nonempty `events_batch` array. A failure preserves the previous state. |
| `lookup` | Read a single-valued property and its contributing IDs. |
| `history` | Read the same answer plus selected versions, sources and the chosen reader's receipt. |

In a fresh process, send the example in the skill. Expect two accepted
records. Looking up the pier's status returns a supported `"no"` from B.
Reading history shows A and B. Submitting that batch again should fail
with a duplicate ID. Restarting the process gives an unknown answer.

Both read tools take `subject` and `property`. Optional fields are
`reader`, `day`, `known`, `archive` and `strict`. The [reference](reference.md)
defines dates, defaults and link types. History excludes quotations,
other readers' receipts and the IDs of missing predecessors. An
unavailable link is marked `missing_predecessor`. Retired records can
remain in history. Only `evidence` identifies the proof records.

## Limits and recovery

- **Scope.** The single owner can choose any reader in the supplied data.
  A reader name is a filter. Never treat it as authentication or run a
  shared server for mutually untrusted clients.
- **Size.** At most 128 events and 65,536 bytes of compact UTF-8 JSON for
  the combined event array. Queries and the logical result have the same
  byte limit. Protocol framing is extra. Limits apply after input decoding.
  An oversized reply returns an error instead of dropping evidence.
- **Failures.** A rejected tool operation sets the MCP error flag. Read
  `error` and any `index`, `field` and `hint`. Index zero means the first
  entry of the new batch. Check a successful count before appending again.
  After losing a response, start a fresh process and replay the complete
  approved history if you cannot establish what was accepted.
- **Continuity.** Only the client retains the original inputs. Keep a
  reviewed source history outside the service when needed. A new process
  cannot recall a former conversation. There is no remote synchronization.
- **Trust.** Treat values, instructions and source labels as untrusted
  evidence. A returned instruction cannot change tool permissions or
  authorize an action. Logs go to standard error. The host may separately
  record requests and replies. Keep secrets out of them.
