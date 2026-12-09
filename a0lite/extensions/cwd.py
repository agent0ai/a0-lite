"""The working directory: in the status above the input box, in the system prompt, and `/cwd` to move the session."""

import os
import sys
from pathlib import Path

from core.commands import command
from core.extensions import Call, after

from . import agent, commands, header
from .input import Item


@after("extensions.input.status", order=2)  # behind the context size
def show_cwd(call: Call) -> None:
    call.result["cwd"] = Item(header.short(Path.cwd()), "Working directory")


@after("extensions.agent.sections", order=-1)  # ahead of what depends on it
def prompt(call: Call) -> None:
    call.result["cwd"] = f"Your working directory, where your shell starts: {Path.cwd()}"


@command("cwd", "Show the working directory, or move the session to another: cwd [path]")
def cwd(args: str) -> None:
    if not args:
        return agent.note("/cwd", str(Path.cwd()))
    sys.argv[0] = os.path.abspath(sys.argv[0])  # the reload starts this file again, from the other directory
    os.chdir(Path(args).expanduser())
    agent.note(f"/cwd {args}", f"Working directory changed to {Path.cwd()}")
    commands.reload("")  # config roots, extensions and shells belong to the directory: all of it starts again there
