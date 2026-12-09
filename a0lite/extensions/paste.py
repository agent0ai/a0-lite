"""Pastes: long text and images enter the input as short markers, and reach the model in full.

`[Pasted 12kb]` stands for pasted text, `[Image]` for an image: from the clipboard with Ctrl+V,
or from the path of an image file pasted or dropped into the terminal. A marker is deleted as one piece.
"""

import base64
import re
import subprocess
from pathlib import Path

from core.extensions import Call, after, before

from . import input as box

MARK = re.compile(r"\[(?:Pasted \d+kb|Image)(?: #\d+)?\]")
LONG = (1000, 10)  # pasted text with more characters or more lines than this is collapsed
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
CLIPBOARD = [  # commands that write the image in the clipboard to stdout as PNG; the first that does is used
    ["wl-paste", "--type", "image/png"],
    ["xclip", "-selection", "clipboard", "-target", "image/png", "-out"],
    ["osascript", "-e", "write (the clipboard as «class PNGf») to (open for access POSIX file \"/dev/stdout\" with write permission)"],
]
pastes: dict[str, str | tuple[str, bytes]] = {}  # marker -> the pasted text, or the media type and bytes of an image

box.KEYS["\x16"] = "paste"  # Ctrl+V


def mark(paste: str | tuple[str, bytes]) -> str:
    """Keep a paste and return the marker that stands for it, numbered from the second of its kind on:
    every further image, and every further text of the same size."""
    label = f"Pasted {max(1, len(paste.encode()) // 1024)}kb" if isinstance(paste, str) else "Image"
    taken = sum(1 for marker, other in pastes.items() if marker.startswith(f"[{label}") and other != paste)
    marker = f"[{label} #{taken + 1}]" if taken else f"[{label}]"
    pastes[marker] = paste
    return marker


def picture(media: str, data: bytes) -> dict:
    """An image as a content part for the model."""
    return {"type": "image_url", "image_url": {"url": f"data:{media};base64,{base64.b64encode(data).decode()}"}}


def clipboard_image() -> bytes | None:
    for command in CLIPBOARD:
        try:
            found = subprocess.run(command, capture_output=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        if found.startswith(b"\x89PNG"):
            return found
    return None


@before("extensions.input.insert")
def collapse(call: Call) -> None:
    """Pasted text that is long, or the path of an image file, goes in as a marker."""
    target, text = call.args
    if target.label:  # dialogs take what is pasted as it is
        return
    path = Path(text.strip().strip("\"'").replace("\\ ", " ")) if len(text) < LONG[0] else Path()
    if path.suffix.lower() in IMAGES and path.is_file():
        call.args = (target, mark((IMAGES[path.suffix.lower()], path.read_bytes())))
    elif len(text) > LONG[0] or text.count("\n") > LONG[1]:
        call.args = (target, mark(text))


@box.on("paste")
def image(target: box.Box, key: str) -> bool:
    """Ctrl+V takes an image from the clipboard."""
    if found := clipboard_image():
        box.insert(target, mark(("image/png", found)))
    return True


@box.on("backspace")
@box.on("delete")
def remove(target: box.Box, key: str) -> bool:
    """Backspace behind a marker and Delete ahead of one remove all of it."""
    for found in MARK.finditer(target.text) if target.anchor is None else ():
        if found[0] in pastes and target.cursor == (found.end() if key == "backspace" else found.start()):
            target.edit(found.start(), found.end())
            return True
    return False


@after("extensions.agent.content")
def expand(call: Call) -> None:
    """The model gets pasted text in place of its marker, and each image once, as a part behind the text."""
    images = {}

    def full(found: re.Match) -> str:
        paste = pastes.get(found[0], found[0])
        if isinstance(paste, str):
            return paste
        images[found[0]] = picture(*paste)
        return found[0]

    text = MARK.sub(full, call.result)
    call.result = [{"type": "text", "text": text}, *images.values()] if images else text
