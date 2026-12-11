"""Chats: an interactive session records its scrollback, so it can be drawn again and resumed.

A chat lives in `~/.a0lite/chats/<id>/`: `meta.json`, `scrollback.jsonl` (what was written and what the
user sent, in order) and `inputs.json` (the last inputs, for Up and Down). It is written to disk
with its first message, not before.
"""

import asyncio
import atexit
import json
import secrets
import shutil
import string
import sys
import time
from pathlib import Path

from core import config, kernel, paths, ui
from core.commands import command
from core.extensions import Call, after, before, extensible

from . import input as box

INPUTS = 10  # inputs kept in inputs.json
UNITS = (("y", 31536000), ("mo", 2592000), ("w", 604800), ("d", 86400), ("h", 3600), ("m", 60), ("s", 1))

meta: dict = {}  # the current chat: id, created, cwd, and what extensions keep there
events: list[dict] = []  # its scrollback in order: {"kind": "out" | "err" | "in", "text": str}
saved = False  # whether the chat is on disk
first = ""  # a command the resumed session runs when it is up
resuming = False  # the next session start continues the loaded chat instead of opening a new one


class Recorder:
    """Stands in for sys.stdout or sys.stderr: passes text on and records it line by line."""

    def __init__(self, stream, kind: str) -> None:
        self.stream, self.kind, self.pending = stream, kind, ""

    def write(self, text: str) -> int:
        written = self.stream.write(text)  # first: a command echoed on the way is recorded ahead of what it wrote
        *lines, self.pending = (self.pending + text).split("\n")
        if lines:
            record(self.kind, "\n".join(lines) + "\n")
        return written

    def __getattr__(self, name: str):
        return getattr(self.stream, name)


def folder() -> Path:
    return paths.HOME / "chats" / meta["id"]


def line(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


def lines(file: Path) -> list[dict]:
    """What a `.jsonl` file holds, one `line` each. A line ends at its line feed only, whatever the text holds."""
    return [json.loads(text) for text in file.read_text(encoding="utf-8").split("\n") if text]


@extensible
def new() -> None:
    """Open an empty chat in memory."""
    global saved
    saved = False
    meta.clear()
    meta.update(
        id="".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(10)),
        created=time.strftime("%Y-%m-%d %H:%M:%S"),
        cwd=str(Path.cwd()),
    )
    events.clear()
    box.history.clear()


@extensible
def record(kind: str, text: str) -> None:
    """Add a piece of scrollback to the chat, and to its file once the chat is saved."""
    events.append({"kind": kind, "text": text})
    if saved:
        with (folder() / "scrollback.jsonl").open("a", encoding="utf-8") as file:
            file.write(line(events[-1]))


@extensible
def save() -> None:
    """Write the chat to disk. Runs on the first message; call it after changing `meta` of a saved chat."""
    global saved
    config.write(folder() / "meta.json", json.dumps(meta, indent=2))
    config.write(folder() / "inputs.json", json.dumps(box.history[-INPUTS:], indent=2))
    if not saved:
        config.write(folder() / "scrollback.jsonl", "".join(map(line, events)))
    saved = True


@extensible
def load(id: str) -> bool:
    """Make a saved chat the current one; False when no chat has this id."""
    global saved
    if not (id.isalnum() and (paths.HOME / "chats" / id / "meta.json").is_file()):
        return False
    meta.clear()
    meta.update(json.loads((paths.HOME / "chats" / id / "meta.json").read_text(encoding="utf-8")))
    events[:] = lines(folder() / "scrollback.jsonl")
    box.history[:] = json.loads((folder() / "inputs.json").read_text(encoding="utf-8"))
    saved = True
    return True


@extensible
def chats() -> list[tuple[str, float, str]]:
    """Saved chats, latest first: (id, time of the last update, last message that was not a command)."""
    found = []
    for log in (paths.HOME / "chats").glob("*/scrollback.jsonl"):
        inputs = json.loads((log.parent / "inputs.json").read_text(encoding="utf-8"))
        message = next((text for text in reversed(inputs) if not text.startswith("/")), "")
        found.append((log.parent.name, log.stat().st_mtime, message))
    return sorted(found, key=lambda chat: -chat[1])


@extensible
def old(days: int) -> list[Path]:
    """The folders of the chats nothing was written to for this many days, without the chat that is open here."""
    before = time.time() - days * 86400
    folders = [folder for folder in (paths.HOME / "chats").glob("*") if folder.is_dir() and folder.name != meta.get("id")]
    return [folder for folder in folders if max(file.stat().st_mtime for file in (folder, *folder.iterdir())) < before]


@after("extensions.commands.cleanup")
def cleanup(call: Call) -> None:
    """A cleanup deletes the old chats, each with all its folder holds."""
    found = old(call.args[0])
    for folder in found:
        shutil.rmtree(folder)
    ui.write(f"Chats deleted: {len(found)}")


@extensible
def age(seconds: float) -> str:
    """A time span in its two largest units, such as `9d 5h`."""
    for (unit, size), (below, part) in zip(UNITS, UNITS[1:]):
        if seconds >= size:
            return f"{int(seconds // size)}{unit} {int(seconds % size // part)}{below}"
    return f"{int(seconds)}s"


@extensible
def listing() -> list[tuple[str, str]]:
    """Saved chats, latest first, as (id, time since the last update and the start of the last message)."""
    now = time.time()
    return [(id, f"{age(now - updated):>7}  {' '.join(message.split())}") for id, updated, message in chats()]


@extensible
def list_chats() -> None:
    """Write the table of saved chats, one per line, cut where it is laid out for a window."""
    if not (found := listing()):
        return ui.write("No saved chats")
    ui.write(ui.paint(f"{'id':10}  {'updated':>7}  last message", "muted"))
    for id, text in found:
        ui.write(f"{id}  {text}{ui.CUT}")


@command("redraw", "Clear the screen and draw the chat again")
def redraw(args: str = "") -> None:
    ui.clear()
    for event in events:
        (box.echo if event["kind"] == "in" else box.show)(event["text"])


@before("extensions.input.resized")
def resized(call: Call) -> None:
    """A terminal re-wraps what is on screen its own way, so a window with a new size gets the chat drawn again."""
    if isinstance(sys.stdout, Recorder):
        redraw()


@command("resume", "Continue a saved chat: resume, or resume <id> [command to run in it]")
async def resume(args: str) -> None:
    global resuming, first
    if not args:  # choose one in a dialog; without a terminal, or with nothing to choose, write the table
        if not (box.asking() and listing()):
            return list_chats()
        if not (args := await box.run(box.Box(label="Resume a chat", choices=listing()))):
            return None
    args, _, first = args.partition(" ")
    if not load(args):
        raise LookupError(f"No chat with the id {args!r}")
    resuming = True
    return await (kernel.start() if isinstance(sys.stdout, Recorder) else kernel.session())


@before("extensions.commands.reload", order=-1)  # while the chat is still whole
def stay(call: Call) -> None:
    """A reload goes on with the chat, when it is on disk; a command it was given is run in it."""
    if saved:
        call.args = (f"resume {meta['id']} {call.args[0]}".strip(),)


@before("core.ui.read", order=-1)  # ahead of the reader, which opens the input box before anything else runs
def run_first(call: Call) -> None:
    global first
    if first:
        asyncio.create_task(kernel.attempt("/" + first.lstrip("/")))
        first = ""


@before("core.kernel.start")
def begin(call: Call) -> None:
    """A session start opens a new chat, or draws the one `resume` loaded. Recording starts here."""
    global resuming
    if not box.on_terminal():
        return
    if not isinstance(sys.stdout, Recorder):
        sys.stdout, sys.stderr = Recorder(sys.stdout, "out"), Recorder(sys.stderr, "err")
    redraw() if resuming else new()
    resuming = False


@before("extensions.input.trace")
def traced(call: Call) -> None:
    record("in", call.args[0])


@after("extensions.input.prompt")
def entered(call: Call) -> None:
    if isinstance(call.result, str):
        if not call.result.startswith("/"):  # a command is recorded when it is echoed
            record("in", call.result)
        if saved:
            save()


@before("core.kernel.message")
def first_message(call: Call) -> None:
    if meta and not saved:
        save()


@atexit.register
@extensible
def farewell() -> None:
    """A session with a saved chat ends: say how to resume it."""
    if saved and isinstance(sys.stdout, Recorder):
        ui.terminal.write(f"To resume the conversation run:\n\x1b[1m{paths.COMMAND} resume {meta['id']}\x1b[0m\n")
