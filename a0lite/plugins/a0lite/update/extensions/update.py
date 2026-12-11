"""Updates: a newer A0 Lite is looked for in the background, offered at the next start, and installed by its own installer."""

import asyncio
import contextlib
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request

import core
from core import config, paths, ui
from core.commands import command
from core.extensions import Call, after, extensible
from extensions import chat, commands, plugins
from extensions.input import Box, asking, run

REPO = "https://github.com/agent0ai/a0lite"
RAW = "https://raw.githubusercontent.com/agent0ai/a0lite"
PYPI = "https://pypi.org/pypi/a0lite/json"
EVERY = 24 * 3600  # seconds between two looks for a newer version
MODES = {"ask": "A start offers an update", "auto": "A start installs an update", "off": "A start does not look for updates"}
OPTIONS = {"check": "Look for an update, install nothing", "-y": "Install an update without asking", **MODES}
UPDATE, LATER, SKIP, OFF = "Update", "Not now", "Skip this version", "Turn update checks off"
USAGE = "update [-y | check | ask | auto | off]"


@extensible
def kind() -> str:
    """How this A0 Lite was installed: `script` by install.sh, `pypi` into a Python environment; empty for a checkout."""
    if paths.ROOT.parent == paths.HOME / "app":
        return "script"
    return "pypi" if "site-packages" in paths.ROOT.parts else ""


@extensible
def mode() -> str:
    """What a start does about updates, one of MODES: `update` in the config, `off` for a checkout, which git updates."""
    return config.load().get("update", "ask") if kind() else "off"


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "a0lite"}), timeout=30) as response:
        return response.read()


@extensible
def latest() -> dict:
    """The newest release: its `version`, and a `notice` for the user when updating to it needs one; blocks."""
    if kind() == "pypi":
        return {"version": json.loads(get(PYPI))["info"]["version"]}
    return json.loads(get(f"{REPO}/releases/latest/download/release.json"))


def state() -> dict:
    """What is known from the last look: `release`, when it was `checked`, and the version to `skip`."""
    file = paths.HOME / "update.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}


def note(**values) -> None:
    config.write(paths.HOME / "update.json", json.dumps({**state(), **values}))


def look() -> dict:
    """Ask for the newest release and keep it for the next start; blocks."""
    found = latest()
    note(release=found, checked=time.time())
    return found


def quiet() -> None:
    """A look that fails says nothing: there may be no network."""
    with contextlib.suppress(Exception):
        look()


def newer(found: dict) -> bool:
    return plugins.satisfies(found["version"], ">" + core.VERSION)


def title(found: dict) -> str:
    return f"A0 Lite update available: v{core.VERSION} -> v{found['version']}"


@extensible
async def install(version: str) -> None:
    """Run the installer of that release, which puts it in place of this installation and keeps its environment."""
    script = await asyncio.to_thread(get, f"{RAW}/v{version}/install.sh")
    path = f"{paths.HOME / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"  # where the installer put uv
    env = {**os.environ, "A0LITE_VERSION": version, "A0LITE_HOME": str(paths.HOME), "PATH": path}
    if launcher := shutil.which(paths.COMMAND):  # the launcher is written again where it is
        env["A0LITE_BIN"] = os.path.dirname(launcher)
    ran = await asyncio.to_thread(subprocess.run, ["sh", "-s"], input=script, env=env, capture_output=True)
    if ran.returncode:
        raise RuntimeError(f"The update failed:\n{(ran.stdout + ran.stderr).decode(errors='replace').strip()}")


@extensible
async def update() -> None:
    """Look again, so that the newest release is the one installed, install it and start it in place of this session."""
    found = await asyncio.to_thread(look)
    if not newer(found):
        return ui.write(f"A0 Lite v{core.VERSION} is up to date")
    if kind() == "pypi":  # whatever manages that environment installs there
        return ui.write(f"{title(found)}. Install it with what installed A0 Lite: uv tool upgrade a0lite, or pip install -U a0lite")
    ui.write(f"Updating A0 Lite v{core.VERSION} -> v{found['version']}...")
    await install(found["version"])
    ui.write(f"A0 Lite v{found['version']} is installed")
    if chat.meta:  # in a session
        commands.reload("")


@extensible
async def offer(found: dict) -> None:
    """Ask whether to update, now, later, never to this version, or never again."""
    rows = [title(found), *filter(None, [found.get("notice")]), "Update now?"]
    choices = [(choice, "") for choice in (UPDATE, LATER, SKIP, OFF)]
    answer = await run(Box(label="\n".join(f"\x1b[1m{row}" for row in rows), choices=choices))
    if answer == UPDATE:
        await update()
    elif answer == SKIP:
        note(skip=found["version"])
    elif answer == OFF:
        config.save({"update": "off"})


@after("core.kernel.start")
async def started(call: Call) -> None:
    """A start offers or installs the update the last look found, then looks again in the background, once a day."""
    how, known = mode(), state()
    if how == "off" or not asking():
        return
    found = known.get("release")
    try:
        if found and newer(found) and found["version"] != known.get("skip"):
            await (update() if how == "auto" else offer(found))
    except Exception as e:
        ui.fail(e)
    if time.time() - known.get("checked", 0) > EVERY:
        threading.Thread(target=quiet, daemon=True).start()


@command("update", "Update A0 Lite, or set what a start does about updates", options=OPTIONS)
async def manage(args: str) -> None:
    if args in MODES:
        config.save({"update": args})
        return ui.write(f"Updates at a start: {args}")
    if args not in ("", "-y", "check"):
        raise ValueError(f"Usage: {USAGE}")
    if not kind():
        raise RuntimeError("This A0 Lite runs from a checkout: update it with git")
    if args == "-y":
        return await update()
    found = await asyncio.to_thread(look)
    if not newer(found):
        return ui.write(f"A0 Lite v{core.VERSION} is up to date")
    if args or not asking():
        notice = f"\n{found['notice']}" if found.get("notice") else ""
        return ui.write(f"{title(found)}{notice}\nInstall it with: {paths.COMMAND} update -y")
    await offer(found)
