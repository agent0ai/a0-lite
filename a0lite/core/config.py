"""Configuration: the `config.json` and `.env` files of all config roots, merged, the closest root winning.

A process reads the config.json files once and keeps them. What it changes applies to itself and is saved,
unless it is `readonly`; another process that runs meanwhile keeps its own until it starts again.
"""

import copy
import json
import os
from pathlib import Path

from core import paths
from core.extensions import Call, before, extensible


started: dict[str, str] = {}  # the environment this process was started with, before .env files joined it
layers: dict[Path, dict] | None = None  # the config.json files as this process knows them, see `known`
readonly = False  # True: what this process changes of the config and of `.env` applies to itself and is not written


def merge(base: dict, new: dict) -> dict:
    """Put new values into base, going into dicts that both have."""
    for key, value in new.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


def closest() -> Path:
    """The config root settings are saved to: the user's own for the closest folder that has any root, else the global one."""
    first = paths.roots()[0]
    if first == paths.ROOT:
        return paths.personal()
    return first if first.is_relative_to(paths.HOME / "config") else paths.personal(first.parent)


def variable(line: str) -> tuple[str, str]:
    """Name and value of a .env line such as `NAME=value` or `export NAME="value"`; an empty name for any other."""
    name, equals, value = line.strip().removeprefix("export ").partition("=")
    return (name.strip(), value.strip().strip("\"'")) if equals and not name.startswith("#") else ("", "")


@extensible
def write(file: Path, text: str) -> None:
    """Replace the text of a file in one step and keep its mode: a crash or another session never leaves half of it."""
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_name(file.name + ".new")
    new.write_text(text, encoding="utf-8")
    if file.exists():
        new.chmod(file.stat().st_mode)
    new.replace(file)


def known() -> dict[Path, dict]:
    """What this process knows of the config.json files, furthest first: as they were when it first asked, with its own changes."""
    global layers
    if layers is None:
        files = (root / "config.json" for root in reversed(paths.roots()))
        layers = {file: json.loads(file.read_text(encoding="utf-8")) for file in files if file.is_file()}
    return layers


def holder(values: dict, keys: tuple[str, ...]) -> dict:
    """The dict that holds the last of these keys, an empty one where the path leads nowhere."""
    for key in keys[:-1]:
        values = values.get(key, {})
    return values


@extensible
def load() -> dict:
    """The config of this process as one dict, the caller's own: the files as it read them once, and what it changed since."""
    merged: dict = {}
    for layer in known().values():
        merge(merged, copy.deepcopy(layer))
    return merged


@extensible
def save(values: dict) -> None:
    """Merge values into the config of this process and into the config.json of the config root settings are saved to."""
    file = closest() / "config.json"
    merge(known().setdefault(file, {}), copy.deepcopy(values))  # the closest file there is: it comes last
    if readonly:
        return
    current = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    write(file, json.dumps(merge(current, values), indent=2) + "\n")


@extensible
def forget(*keys: str) -> None:
    """Take the value under this path of keys out of this process's config and the saved config.json, so the further roots decide it again."""
    file = closest() / "config.json"
    holder(known().get(file, {}), keys).pop(keys[-1], None)
    if readonly:
        return
    current = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    if holder(current, keys).pop(keys[-1], None) is not None:
        write(file, json.dumps(current, indent=2) + "\n")


@extensible
def env() -> dict[str, str]:
    """The variables in the .env files of all config roots."""
    found = {}
    for root in reversed(paths.roots()):
        if (file := root / ".env").is_file():
            found.update(map(variable, file.read_text(encoding="utf-8").splitlines()))
    found.pop("", None)
    return found


@extensible
def set_env(name: str, value: str) -> None:
    """Set a variable for this process and keep it in the `.env` of the global config root, readable by the user only."""
    os.environ[name] = value
    if readonly:
        return
    file = paths.personal() / ".env"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch(mode=0o600)
    file.chmod(0o600)  # also when the file was there already
    kept = [line for line in file.read_text(encoding="utf-8").splitlines() if variable(line)[0] != name]
    write(file, "\n".join([*kept, f"{name}={value}"]) + "\n")


@extensible
def trust(project: Path, trusted: bool) -> None:
    """Keep the user's answer about a project folder in `~/.a0lite/trust.json`, where the folder cannot write it itself."""
    file = paths.HOME / "trust.json"
    known = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    write(file, json.dumps({**known, str(project): trusted}, indent=2) + "\n")


@extensible
def prompt(name: str) -> str:
    """The text of `prompts/<name>.md` of the closest config root that has it, else of the plugin that brings it."""
    from core import plugins  # here, as it is built on this module

    folders = [*(root / "prompts" for root in paths.roots()), *plugins.folders("prompts")]
    file = next(file for folder in folders if (file := folder / f"{name}.md").is_file())
    return file.read_text(encoding="utf-8").strip()


@extensible
def resolve(value: str) -> str:
    """A config value as it is meant: `$NAME` stands for the environment variable NAME."""
    return os.environ.get(value[1:], "") if value.startswith("$") else value


@before("core.kernel.run")
def load_env(call: Call) -> None:
    """Variables from .env files join the environment at boot; one that is already set stays."""
    started.update(os.environ)
    for name, value in env().items():
        os.environ.setdefault(name, value)

