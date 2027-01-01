# Mnemathica AI changes

## 2.0.0a3 · 31 December 2026

Mnemathica AI is the project name. The Python distribution, import,
MCP server and Agent Skill use `mnemathica`. The central class is
`WorldModel`. Its evidence rules are unchanged from 2.0.0a2.

To migrate an example, change `from worldmodel_evidence import World`
to `from mnemathica import WorldModel` and use `WorldModel` for construction
and loading. The short name `mnemathica.World` also refers to the same
class. Use `mnemathica.mcp_server` for the optional server.

Each package owns its own Python types. To transfer a history from
WorldModel Evidence, rebuild it from the original named events.

This first public preview includes the Apache 2.0 license, the manuals
and a standalone Agent Skill alongside the Python distributions.

## 2.0.0a2 · 31 December 2026

Fixed a false conflict in the current Python reader and the MCP tools
that use it. When a desk corrected “direct” to “express” and then to
“local”, withdrawing the last correction brought back “express”.
Canceling that withdrawal used to bring back both “local” and “direct”.
It now restores “local” alone, with the original correction as evidence.

The reader first determines which withdrawals still apply. It then
uses the surviving end of each complete, linear correction chain.
This also fixes withdrawing the last correction of a longer chain.
The full selected history still includes the withdrawals and their
targets. Independent reports can still agree or conflict.

Both strict and default views receive the fix. Replaying affected inputs
can change answers, proof IDs, downstream rules and counts. Pin the
package version when comparing results. No event migration, change to
the MCP interface or new dependency is needed. See the [example](docs/user-manual.md#5-try-a-change-without-rewriting-yesterday)
and [scope](docs/reference.md#corrections-and-withdrawals).

## 2.0.0a1 · 31 December 2026

First local v2 preview with unordered event loading, compact lookups,
optional strict predecessor checks, a bundled Agent Skill and a local
stdio MCP server.
