"""Extension system: any @extensible function can be extended before and after its call.

    @after("core.commands.list_commands")
    def my_extension(call): ...

@before extensions run ahead of the original function, @after extensions behind it.
Within each side the lower `order` runs first.
"""

import importlib
import inspect
import sys
import types
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from core import paths

UNSET: Any = object()  # Call.result until the original function or an extension sets it

Registry = dict[str, list[tuple[int, Callable]]]  # target -> [(order, extension)] sorted by order
_before: Registry = {}
_after: Registry = {}


@dataclass
class Call:
    """One call of an @extensible function, handed to each of its extensions to inspect and change."""

    func: Callable  # the original function
    args: tuple  # change before the call to alter its input
    kwargs: dict
    result: Any = UNSET  # set before the call to skip the original; change after it to alter the output
    exception: BaseException | None = None  # set to raise it; clear after the call to swallow it
    _extras: dict[str, Any] = field(default_factory=dict)  # free space for extensions, lives for this call


def _extend(registry: Registry, target: str, order: int):
    def register(extension: Callable) -> Callable:
        entries = registry.setdefault(target, [])
        entries.append((order, extension))
        entries.sort(key=lambda entry: entry[0])  # stable: equal orders keep load order
        return extension

    return register


def before(target: str, order: int = 0):
    """Run the decorated function before the @extensible function named `module.qualname`."""
    return _extend(_before, target, order)


def after(target: str, order: int = 0):
    """Run the decorated function after the @extensible function named `module.qualname`."""
    return _extend(_after, target, order)


def extensible(func: Callable) -> Callable:
    """Let extensions run around `func`. Async functions also accept async extensions."""
    target = f"{func.__module__}.{func.__qualname__}".replace(".<locals>", "")

    def check(call: Call) -> Any:
        if call.exception:
            raise call.exception
        return None if call.result is UNSET else call.result

    @wraps(func)
    def sync_wrapper(*args, **kwargs):
        call = Call(func, args, kwargs)
        for _, ext in _before.get(target, ()):
            ext(call)
        check(call)
        if call.result is UNSET:
            try:
                call.result = func(*call.args, **call.kwargs)
            except Exception as e:
                call.exception = e
        for _, ext in _after.get(target, ()):
            ext(call)
        return check(call)

    @wraps(func)
    async def async_wrapper(*args, **kwargs):
        call = Call(func, args, kwargs)
        for _, ext in _before.get(target, ()):
            if inspect.isawaitable(pending := ext(call)):
                await pending
        check(call)
        if call.result is UNSET:
            try:
                call.result = await func(*call.args, **call.kwargs)
            except Exception as e:
                call.exception = e
        for _, ext in _after.get(target, ()):
            if inspect.isawaitable(pending := ext(call)):
                await pending
        return check(call)

    return async_wrapper if inspect.iscoroutinefunction(func) else sync_wrapper


def package(name: str, folders: list[Path]) -> None:
    """Make `name` importable as a package whose modules are looked for in these folders, the first that has one."""
    module = sys.modules[name] = types.ModuleType(name)
    module.__path__ = [str(folder) for folder in folders]


def load() -> None:
    """Import every extension module of the hierarchy once; each registers itself via @before / @after."""
    from core import plugins  # here, as it is built on this module

    package("extensions", [root / "extensions" for root in paths.roots()])  # one namespace across all roots
    package("plugins", [])
    packages = ["extensions"]
    plugins.loaded[:] = plugins.enabled()
    for plugin in plugins.loaded:  # one folder each: a plugin is never mixed from several roots
        name = "plugins." + plugin.name.replace("/", ".")
        package(name.rpartition(".")[0], [])
        package(name, [plugin.path])
        packages += [f"{name}.extensions"] * (plugin.path / "extensions").is_dir()
    for name in packages:
        folders = importlib.import_module(name).__path__
        for stem in dict.fromkeys(f.stem for d in reversed(folders) for f in sorted(Path(d).glob("[!_]*.py"))):
            try:
                importlib.import_module(f"{name}.{stem}")
            except Exception as e:
                print(f"a0lite: extension {name}.{stem} failed to load: {e!r}", file=sys.stderr)
