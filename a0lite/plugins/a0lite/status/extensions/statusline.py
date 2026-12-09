"""The status line: short items above the input box, and `/statusline` to choose and order them."""

import time
from dataclasses import dataclass, field
from pathlib import Path

from core import config, ui
from core.commands import command
from core.extensions import Call, after, before, extensible

from extensions import cache, compact, header, wait
from extensions import input as box

LINE = ""  # stands for the line in the dialog: what is under it is not shown
draft: list[str] | None = None  # the dialog's rows while it is open: the status shows them as they would be saved
bar: list[str] = []  # the texts drawn, in order, as the last `input.refresh` found them


@dataclass
class Item:
    """One item of the status line."""

    text: str  # what is shown, one short line that starts with the item's mark; nothing is shown while it is empty
    title: str = ""  # what it is called where items are listed; its name in `items` when empty
    off: bool = False  # not shown until the user turns it on
    _extras: dict = field(default_factory=dict)  # free space for extensions


@extensible
def items() -> dict[str, Item]:
    """All status items by name: here what the bundled extensions have to show. Extensions add theirs to the result."""
    model = config.load().get("model", "").rpartition("/")[2]
    return {
        "cwd": Item(header.short(Path.cwd()), "Working directory"),
        "model": Item(model and "✻ " + model, "Model"),
        "context": Item("⊞ " + compact.short(compact.size()), "Context size"),
        "wait": Item(f"⏳ {max(1, round((wait.until - time.time()) / 60))}m" if wait.timer else "", "Wait"),
        "cache": Item(f"↺ {100 * cache.cached // cache.known}%" if cache.known else "", "Cache hits", off=True),
    }


@extensible
def arranged() -> tuple[list[str], list[str]]:
    """Names of the status items that are shown, in their order, and of those turned off.

    `status` in the config holds `order` and `off`; an item it does not name is shown, behind the ordered ones,
    unless the item itself is `off`.
    """
    if draft is not None:
        return draft[: draft.index(LINE)], draft[draft.index(LINE) + 1 :]
    all, settings = items(), config.load().get("status", {})
    off = [name for name in settings.get("off", []) if name in all]
    on = [name for name in settings.get("order", []) if name in all and name not in off]
    rest = [name for name in all if name not in on + off]
    return on + [name for name in rest if not all[name].off], off + [name for name in rest if all[name].off]


@extensible
def pack(texts: list[str], width: int) -> list[list[str]]:
    """Texts as rows, each the texts of it, no wider than width with two spaces between them. A text is never
    broken: it joins the first row that has room for it, or starts a new one, cut off if it is too wide for a row."""
    packed: list[list[str]] = []
    for text in texts:
        room = next((row for row in packed if box.cells("  ".join(row)) + 2 + box.cells(text) <= width), None)
        if room is None:
            packed.append([text[:width]])
        else:
            room.append(text)
    return packed


@before("extensions.input.refresh")
def ask(call: Call) -> None:
    """The items are asked for when the box is refreshed, not with every key."""
    all = items()
    bar[:] = [all[name].text for name in arranged()[0] if all[name].text]


@after("extensions.input.above")
def draw(call: Call) -> None:
    """The status line right above the box: muted, the first character of an item, its mark, in highlight."""
    mark, hint = ui.COLORS["highlight"], box.STYLE["hint"]
    for row in pack(bar, call.args[0].width):
        call.result.append("  ".join(f"\x1b[{mark}m{text[:1]}\x1b[39;{hint}m{text[1:]}\x1b[22m" for text in row))


def choices(rows: list[str]) -> list[tuple[str, str]]:
    """The dialog's entries: items by title, a shown one with its position beside it, and the line as wide as they are."""
    all = items()
    titles = {name: all[name].title or name for name in rows if name}
    width = max(map(len, titles.values()))
    line = f"\x1b[{box.STYLE['hint']}m{' off below '.center(width + 7, '─')}\x1b[22m"  # muted: it is not an item
    return [
        (f"{titles[name]:<{width}}  ‹ {at + 1} ›" if at < rows.index(LINE) else titles[name] if name else line, "")
        for at, name in enumerate(rows)
    ]


@command("statusline", "Choose and order the items of the status line: statusline [<item> ...]")
async def statusline(args: str) -> None:
    global draft
    if names := args.split():  # the items to show, in order; the others are turned off
        if unknown := [name for name in names if name not in items()]:
            raise ValueError(f"No status item {' '.join(unknown)}. The items are: {' '.join(items())}")
        config.save({"status": {"order": names, "off": [name for name in items() if name not in names]}})
        box.refresh()
    on, off = arranged()
    if names or not box.asking():
        return ui.write(" ".join(on) + (f"  off: {' '.join(off)}" if off else ""))
    rows = draft = [*on, LINE, *off]

    def move(dialog: box.Box, key: str) -> bool:
        """Left and Right carry the highlighted item up and down, across the line too. The line stays."""
        if key not in ("left", "right") or dialog.text:  # while a filter is typed, they move in it
            return False
        at = dialog.picked()
        to = at + (1 if key == "right" else -1)
        if rows[at] != LINE and 0 <= to < len(rows):
            rows[at], rows[to] = rows[to], rows[at]
            dialog.choices, dialog.pick = choices(rows), to
            box.refresh()
        return True

    try:
        if await box.run(box.Box(label="Status line: ← → move, Enter saves", choices=choices(rows), on_key=move)):
            config.save({"status": dict(zip(("order", "off"), arranged()))})
    finally:
        draft = None
        box.refresh()  # as saved, or as it was
