"""Compaction: before the conversation outgrows the model, a summary of it takes its place.

`/context` shows and sets the two limits, `/compact` does it now.
"""

import json
import re

from core import config, ui
from core.commands import command
from core.extensions import Call, after, before, extensible

from . import agent, context, header, llm, skills
from . import input as box
from .statusline import Item

LIMITS = {"compact": 150_000, "limit": 200_000}  # tokens: where compaction starts, and what the model takes at most
counted = (0, 0)  # how many messages the provider last counted, and the tokens it counted for them


@extensible
def limits() -> dict[str, int]:
    """The limits in tokens: `context` in the config over LIMITS."""
    return LIMITS | config.load().get("context", {})


@extensible
def prompt() -> str:
    """What the model is asked to get a summary: `prompts/compaction.md` of the closest config root."""
    return config.prompt("compaction")


def estimate(messages: list[dict]) -> int:
    text = re.sub(r'"data:[^"]*"', "", json.dumps(llm.plain(messages), ensure_ascii=False))  # without the bytes of images
    return len(text) // 4  # about four characters to a token


@extensible
def size() -> int:
    """Tokens in the conversation: what the provider counted with the last reply plus an estimate of what came since."""
    known, tokens = counted if counted[0] <= len(agent.messages) else (0, 0)
    return tokens + estimate(agent.messages[known:])


def short(tokens: int) -> str:
    return f"{tokens // 1000}k"


@extensible
async def compact(instructions: str = "") -> None:
    """Replace the conversation by a summary of it that the model writes; a system prompt at its start stays."""
    global counted
    was = size()
    ui.write("Compacting the conversation")
    ask = {"role": "user", "content": f"{prompt()}\n\n{instructions}".strip()}
    summary = await llm.complete([*agent.messages, ask], lambda text: None)
    start = [agent.opening()] if agent.messages[0]["role"] == "system" else []  # the system prompt as things are now
    agent.restart([*start, {"role": "user", "content": "Summary of our conversation so far:\n\n" + summary["content"]}])
    counted = (0, 0)
    ui.write(f"Compacted {short(was)} to {short(size())} tokens")


@before("core.kernel.message")
async def fit(call: Call) -> None:
    """A message that would take the conversation past the limit: compact first, and refuse what still does not fit."""
    limit = limits()["limit"]
    if agent.messages and size() + estimate([{"content": call.args[0]}]) >= limit:
        await compact()
    if size() + estimate([{"content": call.args[0]}]) >= limit:
        raise RuntimeError(f"The message does not fit the context limit of {short(limit)} tokens. See /context.")


@after("extensions.agent.turn")
async def replied(call: Call) -> None:
    if call.exception is None and size() >= limits()["compact"]:
        await compact()


@after("extensions.agent.keep")
def kept(call: Call) -> None:
    """The size follows the conversation during a turn: a reply brings the provider's count, and what is shown around the box is drawn again."""
    global counted
    if call.args[0]["role"] == "assistant" and (tokens := llm.usage.get("total_tokens")):
        counted = (len(agent.messages), tokens)
    box.refresh()


@after("extensions.chat.new")
@after("extensions.chat.load")
def forget(call: Call) -> None:
    global counted
    counted = (0, 0)


@after("extensions.statusline.items", order=-3)
def item(call: Call) -> None:
    call.result["context"] = Item("⊞ " + short(size()), "Context size")


@command("compact", "Summarize the conversation to free context: compact [what to keep]")
async def compact_now(args: str) -> None:
    if not agent.messages:
        return ui.write("Nothing to compact")
    await compact(args)


def tokens(text: str) -> int:
    """`150k` or `150000` as a number of tokens."""
    return int(float(text.lower().removesuffix("k")) * (1000 if text.lower().endswith("k") else 1))


@extensible
def breakdown() -> list[tuple[str, int]]:
    """Estimated tokens by part of the context: every context file, the skills, the rest of the system prompt, the conversation."""
    sent = agent.messages[:1] if agent.messages[:1] and agent.messages[0]["role"] == "system" else []
    system = len(sent[0]["content"] if sent else agent.system_prompt()) // 4
    parts = [(header.short(file), len(file.read_text(encoding="utf-8")) // 4) for file in context.files()]
    parts.append(("Skills", len(skills.listing()) // 4))
    parts.append(("System prompt", max(0, system - sum(tokens for _, tokens in parts))))
    return [*parts, ("Conversation", estimate(agent.messages[len(sent) :]) if agent.messages[len(sent) :] else 0)]


@extensible
def report() -> list[str]:
    """The lines `/context` writes: the size with the limits, then the breakdown. Extensions add theirs to the result."""
    now = limits()
    lines = [f"{short(size())} used · compacts at {short(now['compact'])} · limit {short(now['limit'])}"]
    lines += ["", "Estimated context window breakdown:"]
    parts = sorted(breakdown(), key=lambda part: -part[1])  # the largest first
    total, width = sum(tokens for _, tokens in parts) or 1, max(len(name) for name, _ in parts)
    for name, count in parts:
        amount = short(count) if count >= 1000 else count
        lines.append(f"{name:<{width}}  {round(100 * count / total):>3}% ~{amount}")
    return lines


@command("context", "Show the context in use, or set its limits: context [<compact at> <limit>]")
def show_context(args: str) -> None:
    if args:
        try:
            compact_at, limit = map(tokens, args.split())
        except ValueError:
            compact_at = limit = 0
        if not 0 < compact_at < limit:
            raise ValueError("Give two token counts, the smaller first: context 150k 200k")
        config.save({"context": {"compact": compact_at, "limit": limit}})
    agent.note(f"/context {args}".strip(), "\n".join(report()))
