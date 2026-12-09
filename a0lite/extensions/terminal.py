"""The terminal tool: shell commands in a bash that stays between calls, in a pseudo-terminal of its own.

The shell's prompt is a marker no output can hold, so the end of a command and its exit code are known
and not guessed. A command that runs long or asks something does not hang the agent: control goes back
with what was printed so far, and the agent waits on, types an answer or resets the session.
"""

import asyncio
import atexit
import codecs
import os
import pty
import re
import secrets
import shlex
import signal
import tempfile
import termios
import time
from pathlib import Path

from core import ui
from core.extensions import Call, after, before

from .tools import LIMIT, Result, shorten, tool

TIMES = {  # seconds until control goes back: without any output, without new output, in total, quiet at a question
    "run": (30, 15, 240, 5),
    "wait": (120, 60, 600, 5),
}
DIALOG = re.compile(r"y/n|yes/no|:\s*$|\?\s*$", re.I)  # what a last line looks like when a program asks
CODES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]|[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]")

shells: dict[int, "Shell"] = {}  # by session number


def clean(text: str) -> str:
    """Terminal output as plain text: without control codes, and of a line that was redrawn only its last state."""
    return "\n".join(line.rstrip("\r").rsplit("\r", 1)[-1] for line in CODES.sub("", text).split("\n"))


class Shell:
    """A bash in a pseudo-terminal. It is busy from a command until its prompt comes back."""

    def __init__(self) -> None:
        marker = f"[a0:{secrets.token_hex(4)}:"
        self.prompt = re.compile(re.escape(marker) + r"(\d+)\]$")
        self.script = Path(tempfile.mkstemp(prefix="a0lite-", suffix=".sh")[1])  # holds the command that is run
        self.raw = self.pending = self.text = ""  # output: not looked at yet, the unfinished last line, for the model
        self.busy, self.status, self.code = True, "0", None  # the first prompt ends the start
        self.turn = asyncio.Lock()  # calls to one shell take turns, in the order they came
        self.started = False  # whether its first prompt was waited for
        env = os.environ | {"PS1": marker + "$?]", "PS2": "", "HISTFILE": "/dev/null", "PAGER": "cat", "GIT_PAGER": "cat"}
        self.pid, self.master = pty.fork()
        if not self.pid:  # the child becomes the shell, with the pseudo-terminal as its terminal
            try:
                mode = termios.tcgetattr(0)
                mode[3] &= ~termios.ECHO  # what is typed is not printed back
                termios.tcsetattr(0, termios.TCSANOW, mode)
                termios.tcsetwinsize(0, (25, 80))
                os.execvpe("bash", ["bash", "--noprofile", "--norc", "--noediting"], env)
            finally:
                os._exit(127)
        os.set_blocking(self.master, False)
        self.decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        self.loop = asyncio.get_running_loop()
        self.loop.add_reader(self.master, self.receive)

    def receive(self) -> None:
        try:
            data = os.read(self.master, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        self.raw += self.decode(data)
        if not data:  # the shell and all that it started are gone
            self.loop.remove_reader(self.master)

    def send(self, text: str) -> None:
        os.write(self.master, text.encode())

    def absorb(self) -> bool:
        """Take in what arrived: whole lines are kept for the model. True when anything came."""
        came, self.raw = self.raw, ""
        *lines, self.pending = (self.pending + came).split("\n")
        if len(self.pending) > LIMIT:  # output without line breaks
            lines, self.pending = [*lines, self.pending], ""
        self.text = shorten(self.text + "".join(clean(line) + "\n" for line in lines))
        if found := self.prompt.search(clean(self.pending)):
            self.busy, self.status, self.pending = False, found[1], clean(self.pending)[: found.start()]
        return bool(came)

    def exited(self) -> int | None:
        """The exit code of the shell once it is gone."""
        if self.code is None:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            self.code = os.waitstatus_to_exitcode(status) if pid else None
        return self.code

    def close(self) -> None:
        """End the shell: it is asked to hang up, which it passes on to what it started, then killed."""
        for sign in (signal.SIGHUP, signal.SIGKILL):
            for _ in range(20):
                if self.exited() is not None:
                    break
                os.kill(self.pid, sign)
                time.sleep(0.05)
        self.loop.remove_reader(self.master)
        os.close(self.master)
        self.script.unlink(missing_ok=True)


async def follow(shell: Shell, mode: str) -> Result:
    """Collect output until the command ends or it is time to hand control back; the text for the model.

    It went well with exit code 0, badly with another or when the shell is gone, and goes on otherwise.
    """
    first, between, total, dialog = TIMES[mode]
    start = last = time.monotonic()
    got = False
    while True:
        now = time.monotonic()
        if shell.absorb():
            last, got = now, True
        tail = clean(shell.pending)
        asks = DIALOG.search(tail.strip() or shell.text.strip().rpartition("\n")[2])
        if not shell.busy:
            note = "" if shell.status == "0" else f"[exit code {shell.status}]"
        elif (code := shell.exited()) is not None:
            note = f"[The shell exited with code {code}. The next command starts a new one.]"
        elif now - start > total:
            note = f"[Still running after {total} seconds. Call without arguments to wait for more output, or reset.]"
        elif not got and now - start > first:
            note = f"[No output for {first} seconds, it may still be running. Call without arguments to wait, or reset.]"
        elif got and now - last > between:
            note = f"[No new output for {between} seconds, it may still be running. Call without arguments to wait, or reset.]"
        elif got and now - last > dialog and asks:
            note = "[It seems to wait for an answer. Type one with `input`, or call without arguments to wait if it does not.]"
        else:
            await asyncio.sleep(0.05)
            continue
        result, shell.text, shell.pending = (shell.text + tail).strip("\n"), "", ""
        ok = shell.status == "0" if not shell.busy else False if shell.exited() is not None else None
        return Result(f"{result}\n{note}".strip() or "[no output]", ok)


DESCRIPTION = """Run a shell command in a bash session on the user's machine and get its output. \
The session stays: working directory, variables and running programs are still there at the next call. \
Control comes back when the command ends, or earlier with a note in [brackets] when it runs long or asks for input. \
Then call again: with `input` to type an answer, with no arguments to wait for more output, or with `reset` to end it. \
Commands that run at the same time each need their own `session`. \
For a command that takes minutes, start it in a session of its own, then run `$A0LITE wait <minutes> <that session>` in another \
and end your turn: you are asked again when it is done, or after the minutes at the latest. \
Search with `rg` where it exists. Read a file before you change it, and only the part you need of a long one. \
A command that succeeded needs no second look: do not read back what you just wrote."""
PARAMETERS = {
    "type": "object",
    "properties": {
        "command": {"type": "string", "description": "Shell command or script to run, of any length."},
        "input": {"type": "string", "description": "Text to type into the running program, Enter is added."},
        "reset": {"type": "boolean", "description": "End the session and everything in it first."},
        "session": {"type": "integer", "description": "Session number, 0 when left out. Another number is another shell."},
    },
}


WORDS = re.compile(r"""'[^']*'?|"(?:\\.|[^"\\])*"?|&&|[^\s|;&()'"]+|\s+|.""")  # of a command line: quoted text, words, and what parts them


@after("extensions.progress.tint")
def syntax(call: Call) -> None:
    """A command in its step's row: what is run in blue, options in purple, quoted text in green, the rest muted."""
    step, text = call.args
    if step.tool != "terminal":
        return
    out, lead = [], True  # lead: the next word is what is run
    for word in WORDS.findall(text):
        quoted, option = word[0] in "'\"", word[0] == "-"
        named = lead and not quoted and not option and "=" not in word and word[0] not in "|;&()"
        color = "green" if quoted else "blue" if named else "purple" if option else "muted"
        lead = word in ("|", ";", "(", "&&") or lead and (word.isspace() or "=" in word)  # behind `A=1` it still comes
        out.append(word if word.isspace() else ui.paint(word, color))
    call.result = "".join(out)


@tool("terminal", DESCRIPTION, PARAMETERS)
async def terminal(command: str = "", input: str = "", reset: bool = False, session: int = 0) -> str | Result:
    shell = shells.get(session)
    if shell and (reset or shell.exited() is not None):
        shell.close()
        shell = None
    if not shell:
        shell = shells[session] = Shell()
    async with shell.turn:
        return await call(shell, command, input, reset)


async def call(shell: Shell, command: str, input: str, reset: bool) -> str | Result:
    """One call in a shell that no other call is using."""
    if not shell.started:
        await follow(shell, "run")  # until its first prompt
        shell.started = True
    shell.absorb()  # a command left running may have ended since
    if command and shell.busy:
        return Result("[A command is still running in this session: wait for it by calling without arguments, or reset.]", False)
    if command:
        shell.script.write_text(command + "\n", encoding="utf-8")
        shell.send(f". {shlex.quote(str(shell.script))}\n")  # typed as one short line, whatever the command holds
    elif input:
        shell.send(input + "\n")
    elif not shell.busy and not (shell.text + shell.pending).strip():  # output of a command that ended between calls is still handed over
        return "[The session was reset.]" if reset else "[Nothing is running in this session.]"
    shell.busy = shell.busy or bool(command or input)
    try:
        return await follow(shell, "run" if command or input else "wait")
    except asyncio.CancelledError:  # the user interrupted the turn: Ctrl+C for what runs, and its output so far is kept
        shell.send("\x03")
        shell.absorb()
        text, shell.text, shell.pending = (shell.text + clean(shell.pending)).strip("\n"), "", ""
        raise asyncio.CancelledError(*[text] * bool(text)) from None


@atexit.register
@after("extensions.chat.new")
@after("extensions.chat.load")
@before("extensions.commands.reload")
def close(call=None) -> None:
    """Shells end with the chat they belong to, and with the process."""
    while shells:
        shells.popitem()[1].close()
