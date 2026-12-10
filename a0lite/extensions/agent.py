"""The agent: what the user says goes to the model together with the conversation so far.

The conversation is kept in the chat's folder as `messages.jsonl`, one message per line, so a resumed
chat goes on where it stopped.
"""

import asyncio
import hashlib

from core import config, kernel, ui
from core.commands import command
from core.extensions import Call, after, before, extensible

from . import chat, llm, session, tools
from . import input as box

messages: list[dict] = []  # the conversation of the current chat, as chat-completions messages
RELOADED = "A0 Lite was reloaded: extensions, skills, context files and settings are read again"
CHANGED = "The <{name}> section of your system prompt changed. This replaces the earlier one:"
CUTS = 3  # replies in a row that may break off and are asked for again
GONE = "The <{name}> section of your system prompt no longer applies."
attachments: list[dict] = []  # content parts that wait to join the conversation


def section(name: str, text: str) -> str:
    """A named part of the system prompt."""
    return f"\n\n<{name}>\n{text}\n</{name}>"


@extensible
def sections() -> dict[str, str]:
    """The parts of the system prompt that depend on where and how A0 Lite runs, by name. Extensions add theirs to the result.

    One that changes during a chat is told to the model again, see `renew`.
    """
    return {}


@extensible
def system_prompt() -> str:
    """What the model is told ahead of the conversation: `prompts/system.md` of the closest config root, then the sections."""
    return config.prompt("system") + "".join(section(name, text) for name, text in sections().items())


def told(parts: dict[str, str]) -> None:
    """Note in the chat what the model knows of the sections: a checksum of each."""
    sums = {name: hashlib.sha256(text.encode()).hexdigest()[:16] for name, text in parts.items()}
    if chat.meta and sums != chat.meta.get("sections"):
        chat.meta["sections"] = sums
        if chat.saved:
            chat.save()


@extensible
def opening() -> dict:
    """The system message that starts a conversation, as things are now."""
    told(sections())
    return {"role": "system", "content": system_prompt()}


@extensible
def renew() -> None:
    """Attach the sections that are not as the model was told them: after a reload, a resume elsewhere, a changed file.

    The system prompt stays as it was sent, so what the provider has cached of the conversation stays valid.
    """
    if not chat.meta:  # without a chat nothing is noted, and nothing outlives the process
        return
    parts, known = sections(), chat.meta.get("sections", {})
    told(parts)
    for name in [*parts, *(name for name in known if name not in parts)]:
        if chat.meta["sections"].get(name) != known.get(name):
            text = CHANGED.format(name=name) + section(name, parts[name]) if name in parts else GONE.format(name=name)
            attach({"type": "text", "text": text})


@extensible
def keep(message: dict) -> None:
    """Add a finished message to the conversation, and to its file when the chat is on disk."""
    messages.append(message)
    if chat.saved:
        with (chat.folder() / "messages.jsonl").open("a", encoding="utf-8") as file:
            file.write(chat.line(message))


@extensible
def restart(start: list[dict]) -> None:
    """Begin the conversation again from these messages; the file of the old one stays as `messages.<n>.jsonl`."""
    file = chat.folder() / "messages.jsonl" if chat.saved else None
    if file and file.is_file():
        file.rename(file.with_name(f"messages.{len(list(file.parent.glob('messages.*.jsonl'))) + 1}.jsonl"))
    messages.clear()
    for message in start:
        keep(message)


@extensible
def content(text: str) -> str | list[dict]:
    """What the model gets for an input: the text itself. Extensions put in what the text only stands for."""
    return text


@extensible
def attach(part: dict) -> None:
    """Hand the model a content part, such as an image. It joins the conversation with the user's next message,
    or during a turn as a message of its own behind the results of the tools that are running."""
    attachments.append(part)


@extensible
def note(command: str, result: str) -> None:
    """A command of the user that the conversation should know of, as `/name arguments`, and what came of it.

    It is shown as an input with the result under it, and the model gets both with the next message.
    Asked from outside the session it is only answered: whoever asked reads the result.
    """
    if session.local():
        box.echo(command)
        chat.record("in", command)
        attach({"type": "text", "text": f"The user ran `{command}`:\n{box.CODE.sub('', result)}".strip()})
    if result:
        ui.write(result)


@extensible
async def more(calls: bool) -> list[str]:
    """Messages that join the turn behind a step, upon which the model is asked again; `calls` says whether
    the step called tools. None here: `steer.py` adds what the user sent meanwhile."""
    return []


def take(content: str | list[dict]) -> str | list[dict]:
    """The content with what is attached behind it; nothing stays attached."""
    if not attachments:
        return content
    parts = [{"type": "text", "text": content}] if isinstance(content, str) else content
    waiting = attachments[:]
    attachments.clear()
    return [*parts, *waiting]


@extensible
def state(text: str) -> None:
    """The model does this now, such as "Thinking"; "" while it waits for its tools. Nothing here: whoever shows a turn extends it."""


@extensible
def stream(text: str) -> None:
    """A piece of a reply arrived."""


@extensible
def say(text: str) -> None:
    """A reply of the model is over: its text, or of one that broke off what came of it."""


@extensible
def count(usage: dict) -> None:
    """A request to the model was answered, with the tokens the provider counted for it."""


@extensible
async def turn(text: str) -> None:
    """Answer a message: the model is asked, its tools run, and it is asked again until it answers without calling one.

    Extensions run around it: behind it `call.exception` says how the turn ended, None, a `CancelledError` when it
    was interrupted, or the error it failed with.
    """
    if not messages:  # the system prompt is built once per conversation and stays as it was sent
        keep(opening())
    else:
        renew()
    if text or attachments:  # `/continue` says nothing
        keep({"role": "user", "content": take(content(text) if text else [])})
    await work(respond)


@extensible
async def work(job, *args) -> None:
    """The model works until `job(*args)` is done: the steps of a turn, a compaction. Whoever shows that extends it;
    behind it `call.exception` says how the work ended, as behind `turn`."""
    await job(*args)


async def respond() -> None:
    """Ask the model, run the tools it calls, and ask it again until it answers without calling one."""
    cuts = 0
    while True:  # until the model answers without calling a tool
        state("Thinking")
        said = []
        try:
            answer = await llm.complete(messages, lambda text: said.append(text) or stream(text), tools.schemas())
        except BaseException as e:  # cut off: what arrived of the reply stays on screen, so it is kept too
            if not (said and isinstance(e, llm.LOST) and (cuts := cuts + 1) <= CUTS):
                if said:
                    keep({"role": "assistant", "content": "".join(said)})
                raise
            say("".join(said))  # the connection broke: the piece stays on screen, and the whole reply is asked for again
            llm.waiting(e)
            continue
        cuts = 0
        count(llm.usage)
        keep(answer)
        if answer["content"]:
            say(answer["content"])
        state("")
        calls = answer.get("tool_calls", [])
        tools.group(len(calls))
        running = [asyncio.create_task(tools.run(call)) for call in calls]  # all at the same time
        try:
            if running:
                await asyncio.wait(running)
        finally:  # every call keeps a result, in the order asked: one that was cut off, what it had so far
            for task in running:
                task.cancel()
            for call, result in zip(calls, await asyncio.gather(*running, return_exceptions=True)):
                kept = result if isinstance(result, str) else tools.INTERRUPTED  # cut off before it began
                keep({"role": "tool", "tool_call_id": call["id"], "content": kept})
        if attachments:  # what the tools attached comes behind all their results
            keep({"role": "user", "content": take([])})
        joined = await more(bool(calls))  # what the user sent meanwhile comes behind the results too
        for message in joined:
            keep({"role": "user", "content": content(message)})
        if not calls and not joined:
            break


@after("core.kernel.message")
async def reply(call: Call) -> None:
    await turn(call.args[0])


@before("extensions.chat.new")
@before("extensions.chat.load")
@before("extensions.compact.compact")
def idle(call: Call | None = None) -> None:
    """The conversation is not replaced under an answer that is being made, other than by that answer itself."""
    if kernel.busy() and kernel.turn is not asyncio.current_task():
        raise RuntimeError("A message is being answered. Press Esc to interrupt it first.")


@before("extensions.commands.reload", order=-2)  # ahead of all that takes the session down
def reloading(call: Call) -> None:
    """A reload leaves the conversation whole and told of it. One during an answer goes on with that answer afterwards."""
    if not chat.saved:
        return
    note("/reload", RELOADED)
    calls = next((message.get("tool_calls", []) for message in reversed(messages) if message["role"] == "assistant"), [])
    answered = {message.get("tool_call_id") for message in messages}
    for cut in calls:  # the calls that run now end with the process
        if cut["id"] not in answered:
            keep({"role": "tool", "tool_call_id": cut["id"], "content": f"[{RELOADED}. What the tools had running has ended.]"})
    if attachments:
        keep({"role": "user", "content": take([])})
    if kernel.busy():
        call.args = ("continue reloaded",)  # what the new session runs first


@command("continue", "Go on with the conversation where it stopped")
@extensible
async def go_on(args: str = "") -> None:
    """The model is asked again without a message: after an interruption, or in a chat that was resumed."""
    idle()
    if not messages:
        raise RuntimeError("There is no conversation to go on with")
    if not args:  # the user's own; after a reload the conversation says what happened
        note("/continue", "")
    await kernel.answer("")


@after("extensions.chat.new")
def forget(call: Call) -> None:
    messages.clear()
    attachments.clear()


@after("extensions.chat.load")
def recall(call: Call) -> None:
    file = chat.folder() / "messages.jsonl"
    if call.result:
        messages[:] = chat.lines(file) if file.is_file() else []
