"""Updates: a newer A0 Lite is looked for in the background of a session, announced above the input box, and installed by its own installer."""

import asyncio
import contextlib
import json
import os
import shutil
import subprocess
import urllib.request

import core
from core import config, paths, ui
from core.commands import command
from core.extensions import Call, after, extensible
from extensions import chat, commands, plugins
from extensions import input as box

REPO = "https://github.com/agent0ai/a0lite"
RAW = "https://raw.githubusercontent.com/agent0ai/a0lite"
PYPI = "https://pypi.org/pypi/a0lite/json"
MODES = {"on": "A start looks for an update and says when there is one", "off": "A start does not look for updates"}
OPTIONS = {"check": "Look for an update, install nothing", "-y": "Install an update without asking", **MODES}
UPDATE, LATER = "Update", "Not now"
USAGE = "update [-y | check | on | off]"

box.KEYS["\x1b[19~"] = "f8"
notice = ""  # what is shown above the input box, until F8
looking: asyncio.Task | None = None  # the look of this process


@extensible
def kind() -> str:
    """How this A0 Lite was installed: `script` by install.sh, `pypi` into a Python environment; empty for a checkout."""
    if paths.ROOT.parent == paths.HOME / "app":
        return "script"
    return "pypi" if "site-packages" in paths.ROOT.parts else ""


@extensible
def mode() -> str:
    """Whether a start looks for updates, one of MODES: `update` in the config, `off` for a checkout, which git updates."""
    return "off" if not kind() or config.load().get("update") == "off" else "on"


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "a0lite"}), timeout=30) as response:
        return response.read()


@extensible
def latest() -> dict:
    """The newest release: its `version`, and a `notice` for the user when updating to it needs one; blocks."""
    if kind() == "pypi":
        return {"version": json.loads(get(PYPI))["info"]["version"]}
    return json.loads(get(f"{REPO}/releases/latest/download/release.json"))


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
async def update(found: dict) -> None:
    """Install this release and start it in place of this session."""
    ui.write(f"Updating to v{found['version']}...")
    await install(found["version"])
    ui.write(f"A0 Lite v{found['version']} is installed")
    if chat.meta:  # in a session
        commands.reload("")


async def check() -> None:
    """Look for a newer release while the session runs, and say so above the input box. A look that fails says nothing: there may be no network."""
    global notice
    with contextlib.suppress(Exception):
        found = await asyncio.to_thread(latest)
        if newer(found):
            mark = ui.paint("▲", f"22;{ui.COLORS['warning']}")  # 22: not dimmed, as the row it stands in is
            notice = mark + box.paint("hint", f" Update available: v{core.VERSION} -> v{found['version']}, run /update (F8 dismiss)")
            box.refresh()


@after("core.kernel.start")
def started(call: Call) -> None:
    """The first start of a session looks for an update in the background."""
    global looking
    if mode() != "off" and box.asking() and not looking:
        looking = asyncio.create_task(check())


@after("extensions.input.notes")
def noted(call: Call) -> None:
    call.result += [notice] * bool(notice)


@box.on("f8")
def dismiss(target: box.Box, key: str) -> bool:
    """F8 takes the notice away. The key goes on to whoever else listens to it."""
    global notice
    notice = ""
    return False


@command("update", "Update A0 Lite, or set whether a start looks for updates", options=OPTIONS)
async def manage(args: str) -> None:
    if args in MODES:
        config.save({"update": args})
        return ui.write(f"Looking for updates at a start: {args}")
    if args not in ("", "-y", "check"):
        raise ValueError(f"Usage: {USAGE}")
    if not kind():
        raise RuntimeError("This A0 Lite runs from a checkout: update it with git")
    ui.write("Checking for updates...")
    found = await asyncio.to_thread(latest)
    if not newer(found):
        return ui.write(f"A0 Lite v{core.VERSION} is up to date")
    ui.write("\n".join(filter(None, [title(found), found.get("notice")])))
    if kind() == "pypi":  # whatever manages that environment installs there
        return ui.write("Install it with what installed A0 Lite: uv tool upgrade a0lite, or pip install -U a0lite")
    if args == "check" or not (args or box.asking()):
        return ui.write(f"Install it with: {paths.COMMAND} update -y")
    if args or await box.run(box.Box(label="Update now?", choices=[(UPDATE, ""), (LATER, "")])) == UPDATE:
        await update(found)
