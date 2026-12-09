"""`/statusline`: which status items are shown above the input box, and in what order."""

from core import config, ui
from core.commands import command
from core.extensions import Call, after, extensible

from extensions import input as box

LINE = ""  # stands for the line in the dialog: what is under it is not shown
draft: list[str] | None = None  # the dialog's rows while it is open: the status shows them as they would be saved


@extensible
def arranged() -> tuple[list[str], list[str]]:
    """Names of the status items that are shown, in their order, and of those turned off.

    `status` in the config holds `order` and `off`; an item it does not name is shown, behind the ordered ones,
    unless the item itself is `off`.
    """
    if draft is not None:
        return draft[: draft.index(LINE)], draft[draft.index(LINE) + 1 :]
    items, settings = box.status(), config.load().get("status", {})
    off = [name for name in settings.get("off", []) if name in items]
    on = [name for name in settings.get("order", []) if name in items and name not in off]
    rest = [name for name in items if name not in on + off]
    return on + [name for name in rest if not items[name].off], off + [name for name in rest if items[name].off]


@after("extensions.input.visible")
def arrange(call: Call) -> None:
    items = box.status()
    call.result = [items[name].text for name in arranged()[0] if items[name].text]


def choices(rows: list[str]) -> list[tuple[str, str]]:
    """The dialog's entries: items by title, a shown one with its position beside it, and the line as wide as they are."""
    items = box.status()
    titles = {name: items[name].title or name for name in rows if name}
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
        if unknown := [name for name in names if name not in box.status()]:
            raise ValueError(f"No status item {' '.join(unknown)}. The items are: {' '.join(box.status())}")
        config.save({"status": {"order": names, "off": [name for name in box.status() if name not in names]}})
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
