"""Tools: what the model can call. An extension adds one with `@tool`; every call is a step of the progress shown."""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from core.extensions import after, extensible

from . import progress

LIMIT = 20_000  # characters of a result the model gets; of more, the start and the end
INTERRUPTED = "[Interrupted by the user]"  # ends the result of a call that was cut off, behind what it had so far


@dataclass
class Result:
    """What a tool may return in place of plain text, to say how it went."""

    text: str  # for the model
    ok: bool | None = True  # False: it failed; None: it goes on, such as a command still running
    _extras: dict[str, Any] = field(default_factory=dict)  # free space for extensions


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema of the arguments
    run: Callable[..., Awaitable[str | Result]]  # receives the arguments as keywords
    _extras: dict[str, Any] = field(default_factory=dict)  # free space for extensions


@extensible
def list_tools() -> dict[str, Tool]:
    """All tools by name. Extensions add theirs to the result."""
    return {}


def tool(name: str, description: str, parameters: dict[str, Any]):
    """Register the decorated `async fn(**arguments) -> str | Result` as a tool by extending list_tools."""

    def register(fn: Callable[..., Awaitable[str | Result]]) -> Callable[..., Awaitable[str | Result]]:
        found = Tool(name, description, parameters, fn)
        after("extensions.tools.list_tools")(lambda call: call.result.update({name: found}))
        return fn

    return register


@extensible
def schemas() -> list[dict]:
    """The tools the way chat completions takes them in `tools`."""
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
        for t in list_tools().values()
    ]


@extensible
def title(name: str, arguments: dict[str, Any]) -> str:
    """A call in a few words for the user: its text arguments, or the name of the tool when it has none."""
    return " ".join(value for value in arguments.values() if value and isinstance(value, str)) or name


@extensible
def shorten(text: str) -> str:
    """A text of at most LIMIT characters: of a longer one the start and the end."""
    half = LIMIT // 2
    return text if len(text) <= LIMIT else f"{text[:half]}\n[... output shortened ...]\n{text[-half:]}"


@extensible
async def run(call: dict) -> str:
    """Run one tool call of the model as a step of the progress shown; the result as text, also when it failed.

    Cancelled, it still returns: what the tool raised the CancelledError with, its output so far, and INTERRUPTED.
    """
    tools, name, step = list_tools(), call["function"]["name"], None
    try:
        if name not in tools:
            raise LookupError(f"Unknown tool {name!r}. The tools are: {', '.join(tools)}")
        arguments = json.loads(call["function"]["arguments"] or "{}")
        step = progress.start(title(name, arguments), name)
        result = await tools[name].run(**arguments)
    except asyncio.CancelledError as e:
        result = Result("\n".join([*filter(None, e.args), INTERRUPTED]), False)
    except Exception as e:
        result = Result(f"Error: {e}", False)
    result = result if isinstance(result, Result) else Result(result)
    progress.finish(step or progress.start(name or "?"), result.ok)
    return shorten(result.text)
