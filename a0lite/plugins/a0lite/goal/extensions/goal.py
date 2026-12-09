"""`/goal`: an objective the agent keeps working on.

While the goal is active the agent is asked again after every turn, with `prompts/goal.md`, until the
goal rests: the agent finishes it, fails it or pauses it from its own shell, or the user does.
"""

import asyncio

from core import config, kernel, ui
from core.commands import command
from core.extensions import Call, after, before, extensible

from extensions import agent, chat, session, steer, wait
from extensions import input as box

RESTS = {"pause": "paused", "finish": "finished", "fail": "failed"}  # what the agent or the user ends the work with
WORDS = (*RESTS, "resume", "clear", "edit")  # the whole argument is one of them, or it is the text of a goal
LIMIT = 50  # rounds in a row, unless `goal.limit` in the config says otherwise
STALLED = 2  # rounds in a row without a tool call that pause the goal
rounds = 0  # asked in a row since the goal was set or resumed
idle = 0  # of the last rounds, those answered without a tool call


def goal() -> dict:
    """The goal of the chat as `{"text": ..., "state": ...}`, empty without one."""
    return chat.meta.get("goal", {})


def limit() -> int:
    return config.load().get("goal", {}).get("limit", LIMIT)


def describe() -> str:
    return f"Goal {goal()['state']}: {goal()['text']}" if goal() else "No goal"


@extensible
def put(state: str) -> None:
    """Give the goal a state; "" takes the goal away. It is kept with the chat."""
    chat.meta["goal"]["state"] = state
    if not state:
        del chat.meta["goal"]
    if chat.saved:
        chat.save()
    box.refresh()


@extensible
def ask() -> None:
    """Have the agent work on the goal for another round: when it is active, and nothing else is going on or comes first."""
    global rounds, idle
    if goal().get("state") != "active" or kernel.busy() or wait.timer or steer.waiting or steer.queued:
        return
    last = next((message["role"] for message in reversed(agent.messages) if message["role"] in ("tool", "user")), "")
    idle = idle + 1 if rounds and last != "tool" else 0  # the turn before did nothing but talk
    if idle >= STALLED or rounds >= limit():
        put("paused")
        why = "no progress" if idle >= STALLED else f"{limit()} rounds"
        return ui.write(f"Goal paused after {why}. It goes on with /goal resume.")
    rounds += 1
    ui.write(ui.paint(f"Goal round {rounds}", "muted"))
    steer.start(kernel.answer(config.prompt("goal").replace("{goal}", goal()["text"])))


@before("core.kernel.message")
def watch(call: Call) -> None:
    """A turn that is interrupted pauses the goal; one that ends is followed by the next round."""
    if kernel.turn is asyncio.current_task():
        kernel.turn.add_done_callback(lambda turn: goal().get("state") == "active" and (put("paused") if turn.cancelled() else ask()))


@after("core.kernel.message")
def failed(call: Call) -> None:
    if call.exception and goal().get("state") == "active":  # no round after an error: it would fail the same way
        put("paused")


@after("plugins.a0lite.status.extensions.statusline.items", order=1)  # behind the title
def show(call: Call) -> None:
    from plugins.a0lite.status.extensions.statusline import Item  # there when this runs: it is that plugin's function

    text, state = goal().get("text", ""), goal().get("state", "")
    short = " ".join(text.split())[:30] + "…" * (len(text) > 30)
    call.result["goal"] = Item(text and f"◎ {short}" + f" ({state})" * (state != "active"), "Goal")


@command("goal", "Keep the agent working on a goal: goal <text>, or goal pause | resume | finish | fail | clear | edit | limit <rounds>")
def set_goal(args: str = "") -> None:
    global rounds, idle
    word, amount = args.strip(), args.strip().removeprefix("limit ").strip()
    if not chat.meta:
        raise RuntimeError("There is no chat to give a goal outside a session")
    if not word:
        return ui.write(describe())
    if word.startswith("limit ") and amount.isdigit():
        config.save({"goal": {"limit": int(amount)}})
        return agent.note(f"/goal {word}", f"A goal is paused after {amount} rounds in a row")
    if word in WORDS and not goal():
        raise RuntimeError("There is no goal")
    if word == "edit":  # the goal comes into the input box as the command that sets it
        if session.local():
            box.boxes[0].edit(0, len(box.boxes[0].text), "/goal " + goal()["text"])
            box.draw(box.boxes[-1])
        return None
    if word not in (*RESTS, "clear"):  # a text is a new goal; it and a resumed one are worked on from now
        chat.meta["goal"] = goal() if word == "resume" else {"text": word}
        rounds = idle = 0
    put({**RESTS, "clear": ""}.get(word, "active"))
    agent.note(f"/goal {word}", describe() if goal() else "Goal cleared")
    ask()
