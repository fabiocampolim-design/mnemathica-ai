"""Drive the optional server over real stdio, without a model or a network."""

import asyncio
import json
import sys
import unittest
from contextlib import asynccontextmanager
from importlib.util import find_spec

from mnemathica import WorldModel, __version__, local


@asynccontextmanager
async def connect():
    # Import the optional SDK only when running the protocol tests.
    import mcp

    # In an installed-wheel check, -I makes it impossible for the child to
    # pick up a source checkout by accident. Also allow local source tests.
    options = [
        "-IB" if sys.flags.isolated else "-B",
        "-m",
        "mnemathica.mcp_server",
    ]
    params = mcp.StdioServerParameters(command=sys.executable, args=options)
    async with (
        mcp.stdio_client(params) as streams,
        mcp.ClientSession(*streams) as session,
    ):
        initialized = await session.initialize()
        # Check the name actually advertised on the wire. A host can assign
        # its own local label even when it launched the wrong executable.
        if initialized.server_info.name != "mnemathica":
            raise RuntimeError("Unexpected MCP server identity")
        if initialized.server_info.version != __version__:
            raise RuntimeError("Client package and server versions differ")
        yield session


@unittest.skipUnless(find_spec("mcp"), "Install the optional mcp extra for stdio tests")
class Protocol(unittest.TestCase):
    def test_restore_correction_across_appends(self):
        asyncio.run(self.restore_correction())

    async def restore_correction(self):
        # Client and Python author see the same source editions. Compare
        # against fixed answers too, so a bug shared by both cannot pass.
        slot = {"subject": "train", "property": "route"}
        rows = [
            {"id": "a", "value": "direct"},
            {"id": "b", "kind": "correction", "target": "a", "value": "express"},
            {"id": "c", "kind": "correction", "target": "b", "value": "local"},
            {"id": "d", "kind": "withdraw", "target": "c"},
            {"id": "e", "kind": "withdraw", "target": "d"},
        ]
        for day, row in enumerate(rows):
            row.update(slot)
            source = local("desk", f"board@{day}", day=day, reader="Jo")
            row["origin"] = source.model_dump(mode="json")

        async with connect() as session:

            async def call(name, args):
                result = await session.call_tool(name, args)
                self.assertFalse(result.is_error)
                return result.structured_content

            for start, stop, key, value in [
                (0, 3, "c", "local"),
                (3, 4, "b", "express"),
                (4, 5, "c", "local"),
            ]:
                batch = rows[start:stop]
                reply = await call("record_events", {"events_batch": batch})
                self.assertEqual(reply, {"added": len(batch), "total": stop})
                world = WorldModel.from_events(rows[:stop])
                for mode in ({}, {"strict": True}):
                    focus = {"reader": "Jo", "day": 5, "known": 5, "archive": 5} | mode
                    answer = await call("lookup", slot | focus)
                    self.assertEqual(
                        answer,
                        {"status": "supported", "value": value, "evidence": [key]},
                    )
                    view = world.view(allow="snapshot", **focus)
                    self.assertEqual(answer, view.lookup("train", "route"))
                    detail = await call("history", slot | focus)
                    records = detail.pop("records")
                    self.assertEqual(detail, answer)
                    self.assertEqual([r["id"] for r in records], list("abcde"[:stop]))
                    self.assertEqual(
                        [r.get("target") for r in records],
                        [None, "a", "b", "c", "d"][:stop],
                    )
                    self.assertEqual(
                        [r["source"] for r in records],
                        [f"board@{i}" for i in range(stop)],
                    )

    def test_two_fresh_processes(self):
        asyncio.run(self.scenario())

    async def scenario(self):
        async def call(tool, args, *, error=False):
            result = await client.call_tool(tool, args)
            self.assertEqual(result.is_error, error, result.content)
            payload = json.loads(result.content[0].text)
            self.assertEqual(result.structured_content, payload)
            return payload

        # Follow the skill example verbatim. Documentation drift should break
        # a test instead of making a new agent guess how the server works.
        from importlib.resources import files

        skill = (
            files("mnemathica")
            .joinpath("skills/mnemathica/SKILL.md")
            .read_text(encoding="utf-8")
        )
        self.assertEqual(skill.splitlines()[1], "name: mnemathica")
        batch = json.loads(skill.split("```json")[1].split("```")[0])
        q = {"subject": "pier", "property": "open", "strict": True}
        async with connect() as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            self.assertEqual(set(tools), {"record_events", "lookup", "history"})
            self.assertFalse(tools["record_events"].annotations.read_only_hint)
            self.assertTrue(tools["lookup"].annotations.read_only_hint)
            self.assertTrue(tools["history"].annotations.read_only_hint)
            self.assertEqual(
                await call("record_events", batch), {"added": 2, "total": 2}
            )
            wanted = {"status": "supported", "value": "no", "evidence": ["B"]}
            self.assertEqual(await call("lookup", q), wanted)
            records = (await call("history", q))["records"]
            self.assertEqual([r["id"] for r in records], ["A", "B"])
            self.assertEqual(records[1]["target"], "A")

            # A valid first row must not survive a later failure in its batch.
            first = dict(batch["events_batch"][1], id="D")
            rejected = await call(
                "record_events", {"events_batch": [first, first]}, error=True
            )
            self.assertEqual((rejected["error"], rejected["index"]), ("duplicate", 1))
            self.assertEqual(await call("lookup", q), wanted)
            accepted = await call("record_events", {"events_batch": [first]})
            self.assertEqual(accepted["total"], 3)
            self.assertEqual((await call("lookup", q))["status"], "conflict")

            # Even a forged grant, boolean day or failed validation cannot
            # broaden access or echo the supplied private string in an error.
            for extra in [
                {"day": True},
                {"day": "private"},
                {"strict": 1},
                {"allow": "private"},
                {"reader": ""},
                {"archive": -1},
            ]:
                answer = await call("lookup", q | extra, error=True)
                self.assertNotIn("private", str(answer))
            for oversized, reason in [
                ([first] * 129, "event_limit"),
                ([dict(first, value="a" * 65536)], "invalid_or_oversize"),
            ]:
                reply = await call(
                    "record_events", {"events_batch": oversized}, error=True
                )
                self.assertEqual(reply["error"], reason)

            # The visible successor must not expose its hidden predecessor,
            # other readers' receipts or the issuer's private quotation.
            original = dict(
                first,
                id="hidden-id",
                subject="east",
                origin=local(reader="else").model_dump(mode="json"),
            )
            source = local(source="note@2", readers=["Jo", "else"]).model_dump(
                mode="json"
            )
            source["quote"] = "hidden-quote"
            later = dict(
                original,
                id="public",
                kind="correction",
                target="hidden-id",
                origin=source,
            )
            await call("record_events", {"events_batch": [later, original]})
            history = await call("history", q | {"subject": "east", "reader": "Jo"})
            self.assertEqual(history["status"], "incomplete")
            self.assertTrue(history["records"][0]["missing_predecessor"])
            for protected in ("hidden-id", "hidden-quote", "else"):
                self.assertNotIn(protected, str(history))

        # A newly started server cannot recover records from a former client.
        async with connect() as client:
            self.assertEqual(
                await call("lookup", q), {"status": "unknown", "evidence": []}
            )
