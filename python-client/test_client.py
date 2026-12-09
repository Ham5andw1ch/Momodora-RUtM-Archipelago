import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from client import Room


class VerboseCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_watcher_reports_are_quiet_until_enabled(self):
        room = Room(SimpleNamespace())
        with patch("builtins.print") as output:
            room.report("hidden report")
            self.assertFalse(output.called)

            lines = asyncio.Queue()
            await lines.put("/verbose on")
            await lines.put("/quit")
            await room.commands(AsyncMock(), lines)

            room.report("visible report")
            self.assertEqual([call.args[0] for call in output.call_args_list], [
                "Verbose logging is on.",
                "visible report",
            ])

    async def test_verbose_can_be_disabled_again(self):
        room = Room(SimpleNamespace())
        room.verbose = True
        lines = asyncio.Queue()
        await lines.put("/verbose off")
        await lines.put("/quit")
        with patch("builtins.print") as output:
            await room.commands(AsyncMock(), lines)
            room.report("hidden report")

        self.assertEqual([call.args[0] for call in output.call_args_list], [
            "Verbose logging is off.",
        ])