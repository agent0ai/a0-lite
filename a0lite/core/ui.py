"""User interface: the only way text comes in and goes out. Core is plain stdin/stdout."""

import sys

from core.extensions import extensible

terminal = sys.stdout  # the real terminal, for what must not be recorded as scrollback: boxes, bars, control codes
COLORS = {  # SGR codes by role, shared by all extensions
    "primary": "39",  # main text
    "highlight": "38;2;180;190;254",
    "muted": "2",  # secondary text
    "success": "32",
    "error": "31",
    "warning": "33",  # what the user should look at, and nothing has failed
    "userbg": "48;5;236",  # background of what the user types
    "bar": "48;5;243",  # a cell filled with a muted gray: terminals do not dim a reversed cell
}


@extensible
def paint(text: str, color: str, bold: bool = False) -> str:
    """Text in a color from COLORS, plain when stdout is not a terminal."""
    if not sys.stdout.isatty():
        return text
    return f"\x1b[{'1;' * bold}{COLORS[color]}m{text}\x1b[0m"


@extensible
def write(text: str = "", error: bool = False, end: str = "\n") -> None:
    """Show text to the user; `end=""` continues the line, for text that arrives in pieces."""
    print(text, end=end, file=sys.stderr if error else sys.stdout, flush=True)


@extensible
def clear() -> None:
    """Clear the screen and its scrollback."""
    terminal.write("\x1b[2J\x1b[3J\x1b[H")


@extensible
async def read() -> str | None:
    """Next user input, None at end of input."""
    line = sys.stdin.readline()
    return line.rstrip("\n") if line else None
