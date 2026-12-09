"""`/image`: show the model an image file. The agent calls it from its shell to look at a picture."""

from pathlib import Path

from core import ui
from core.commands import command

from extensions import agent, paste


@command("image", "Show the model an image file: image <path>")
def image(args: str) -> None:
    path = Path(args.strip().strip("\"'")).expanduser()
    if path.suffix.lower() not in paste.IMAGES or not path.is_file():
        raise ValueError(f"Not an image file: {args}")
    agent.attach({"type": "text", "text": f"Image {path}:"})
    agent.attach(paste.picture(paste.IMAGES[path.suffix.lower()], path.read_bytes()))
    ui.write(f"Attached {path}")
