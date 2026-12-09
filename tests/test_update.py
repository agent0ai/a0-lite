"""Updates: what a look finds is kept for the next start, offered there, and installed on request."""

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
        self.assertEqual(self.update.mode(), "ask")
        await self.update.manage("check")
        self.assertIn("A0 Lite update available: v1.0.2 -> v1.6.3\nInstall it with:", self.written[-1])
        self.assertEqual(self.update.state()["release"], {"version": "1.6.3"})  # kept for the next start
        self.release = {"version": "1.7.0", "notice": "Read this"}  # released since: the update looks again
        await self.update.manage("-y")
        self.assertEqual((self.installed, self.written[-1]), (["1.7.0"], "A0 Lite v1.7.0 is installed"))
        self.release = {"version": "1.0.2"}
        await self.update.manage("-y")
        self.assertEqual((self.installed, self.written[-1]), (["1.7.0"], "A0 Lite v1.0.2 is up to date"))
        self.kind = "pypi"
        self.release = {"version": "2.0"}
        await self.update.manage("-y")
        self.assertIn("pip install -U a0lite", self.written[-1])
        await self.update.manage("auto")
        self.assertEqual((self.update.mode(), json.loads((paths.personal() / "config.json").read_text())), ("auto", {"update": "auto"}))

    async def test_start_offers_what_the_last_look_found_unless_skipped_or_off(self):
        asked = []

        async def answer(call):
            asked.append(call.args[0].label)
            call.result = self.answers.pop(0)

        extensions.before("extensions.input.run")(answer)
        extensions.before("extensions.input.asking")(lambda call: setattr(call, "result", True))
        self.update.note(release=self.release, checked=9e12)  # looked just now: the start does not look again
        self.answers = [self.update.LATER, self.update.SKIP, self.update.UPDATE, self.update.OFF]
        await self.update.started(None)
        self.assertEqual(asked, ["\x1b[1mA0 Lite update available: v1.0.2 -> v1.6.3\n\x1b[1mUpdate now?"])
        await self.update.started(None)  # skipped from here on
        await self.update.started(None)
        self.assertEqual((len(asked), self.installed), (2, []))
        self.release = {"version": "1.7.0"}
        self.update.note(release={"version": "1.6.9"})  # a newer one is offered again
        await self.update.started(None)
        self.assertEqual((len(asked), self.installed), (3, ["1.7.0"]))  # installed is what the look at that moment finds
        await self.update.started(None)
        self.assertEqual((len(asked), self.update.mode()), (4, "off"))
        await self.update.started(None)
        self.assertEqual(len(asked), 4)
