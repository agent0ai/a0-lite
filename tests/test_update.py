"""Updates: a session says above its input box that there is one, and it is installed on request."""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core
from core import config, extensions, paths


class UpdateTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(paths, "HOME", self.home / ".a0lite"))
        self.enterContext(mock.patch.object(config, "layers", None))  # a process that has read no config yet
        self.enterContext(mock.patch.dict(sys.modules))
        self.enterContext(mock.patch.dict(os.environ))
        self.enterContext(mock.patch.object(core, "VERSION", "1.0.2"))
        self.addCleanup(extensions._before.clear)
        self.addCleanup(extensions._after.clear)
        self.addCleanup(extensions._wrap.clear)
        self.addCleanup(os.chdir, os.getcwd())
        paths.personal().mkdir(parents=True)
        os.chdir(self.home)
        extensions.load()
        import plugins.a0lite.update.extensions.update as update

        self.update, self.written, self.installed, self.release = update, [], [], {"version": "1.6.3"}
        target = "plugins.a0lite.update.extensions.update"
        extensions.before("core.ui.write")(lambda call: setattr(call, "result", self.written.append(call.args[0])))
        extensions.before(f"{target}.latest")(lambda call: setattr(call, "result", dict(self.release)))
        extensions.before(f"{target}.install")(lambda call: setattr(call, "result", self.installed.append(call.args[0])))
        self.kind = "script"
        extensions.after(f"{target}.kind")(lambda call: setattr(call, "result", self.kind))

    async def test_checkout_is_left_to_git_and_an_installation_is_updated_to_the_newest_release(self):
        self.kind = ""
        with self.assertRaisesRegex(RuntimeError, "checkout"):
            await self.update.manage("check")
        self.assertEqual(self.update.mode(), "off")
        self.kind = "script"
        self.assertEqual(self.update.mode(), "on")
        await self.update.manage("check")
        self.assertEqual(self.written, ["Checking for updates...", "A0 Lite update available: v1.0.2 -> v1.6.3", f"Install it with: {paths.COMMAND} update -y"])
        self.release = {"version": "1.7.0", "notice": "Read this"}
        await self.update.manage("-y")
        self.assertEqual(self.written[-3:], ["A0 Lite update available: v1.0.2 -> v1.7.0\nRead this", "Updating to v1.7.0...", "A0 Lite v1.7.0 is installed"])
        self.assertEqual(self.installed, ["1.7.0"])
        self.release = {"version": "1.0.2"}
        await self.update.manage("-y")
        self.assertEqual((self.installed, self.written[-1]), (["1.7.0"], "A0 Lite v1.0.2 is up to date"))
        self.kind = "pypi"
        self.release = {"version": "2.0"}
        await self.update.manage("-y")
        self.assertIn("pip install -U a0lite", self.written[-1])
        await self.update.manage("off")
        self.assertEqual((self.update.mode(), json.loads((paths.personal() / "config.json").read_text())), ("off", {"update": "off"}))

    async def test_session_says_above_its_box_that_there_is_an_update_until_f8_and_the_command_asks(self):
        import extensions.input as box

        asked = []

        async def answer(call):
            asked.append(call.args[0].label)
            call.result = self.answers.pop(0)

        extensions.before("extensions.input.run")(answer)
        extensions.before("extensions.input.asking")(lambda call: setattr(call, "result", True))
        seen = mock.Mock(return_value=False)
        box.on("f8")(seen)  # someone else who listens to the key
        self.update.started(None)
        self.update.started(None)  # one look for a process
        looking = self.update.looking
        await looking
        self.assertEqual(box.notes(), ["▲\x1b[2m Update available: v1.0.2 -> v1.6.3, run /update (F8 dismiss)"])
        box.press(box.Box(), "f8")
        self.assertEqual((box.notes(), seen.call_count, self.update.looking), ([], 1, looking))
        self.answers = [self.update.LATER, self.update.UPDATE]
        await self.update.manage("")
        self.assertEqual((asked, self.installed), (["Update now?"], []))
        self.assertEqual(self.written[-1], "A0 Lite update available: v1.0.2 -> v1.6.3")
        await self.update.manage("")
        self.assertEqual((self.installed, self.written[-1]), (["1.6.3"], "A0 Lite v1.6.3 is installed"))
        self.update.looking = None
        await self.update.manage("off")  # no look from here on
        self.update.started(None)
        self.assertIsNone(self.update.looking)
