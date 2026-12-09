"""`/wait`: the next turn starts by itself in a number of minutes, or when a terminal session is done, and the model is not asked in between."""

import asyncio
import contextvars
import time

from core import kernel, ui
from core.commands import command
from core.extensions import Call, after

from . import agent, chat, terminal
from . import input as box
from .statusline import Item

timer: asyncio.Task | None = None  # set while a wait runs
until = 0.0  # when it is over


def done(watched: dict[int, terminal.Shell]) -> str:
    """The first watched terminal session whose command ended, as words for the agent; empty while all run."""
    for number, shell in watched.items():
        shell.absorb()
        if not shell.busy:
            return f"Terminal session {number} finished with exit code {shell.status}. Call it without arguments for its output, then continue."
        if shell.exited() is not None:
            return f"Terminal session {number} exited. Continue."
    return ""


async def wake(minutes: float, watched: dict[int, terminal.Shell]) -> None:
    """Sleep until the time is over or a watched terminal session is done, let an answer that is being made end, then have the agent go on."""
    global timer
    while not (found := done(watched)) and time.time() < until:
        await asyncio.sleep(0.5 if watched else max(0, until - time.time()))
    while kernel.busy():
        await asyncio.wait([kernel.turn])
    timer = None
    box.refresh()
    ui.write(ui.paint(found.partition(".")[0] if found else f"Waited {minutes:g} minutes", "muted"))
    await kernel.answer(found or f"The wait of {minutes:g} minutes is over. Continue.")


@after("extensions.chat.new")
@after("extensions.chat.load")
def stop(call: Call | None = None) -> None:
    global timer
    if timer:
        timer.cancel()
        timer = None


@after("extensions.statusline.items", order=-2)
def item(call: Call) -> None:
    call.result["wait"] = Item(f"⏳ {max(1, round((until - time.time()) / 60))}m" if timer else "", "Wait")


@command("wait", "Continue automatically after N minutes, or sooner when a terminal session is done: wait <N> [terminal session ...]; wait 0 cancels")
def wait(args: str) -> None:
    global timer, until
    try:
        minutes, *numbers = args.split()
        minutes, numbers = float(minutes), [int(number) for number in numbers]
    except ValueError:
        minutes = -1
    if minutes < 0 or not chat.meta:
        raise ValueError("Usage, inside a session: wait <N> [terminal session ...]")
    watched = {number: terminal.shells.get(number) for number in numbers}
    for number, shell in watched.items():
        if not shell or not shell.busy:
            raise ValueError(f"Nothing is running in terminal session {number}")
    stop()
    if minutes:
        until = time.time() + minutes * 60
        work = wake(minutes, watched)  # in a context of its own: it belongs to the session, not to whoever asked for it
        timer = asyncio.create_task(work, context=contextvars.Context())
    sooner = f", or sooner when terminal session {' or '.join(map(str, watched))} is done" * bool(watched)
    said = f"Waiting {minutes:g} minutes{sooner}, then continuing automatically" if minutes else "Wait cancelled"
    agent.note(f"/wait {args}", said)
    box.refresh()
