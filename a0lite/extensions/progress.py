"""Progress: a turn of the agent, written as it happens, over one line that says where the turn stands.

A reply of the model goes into the scrollback line by line as it arrives, a row per tool call when
the call ends. What is not whole yet, the last line of a reply or a step that runs, changes above the
input box, and under it the line: what the model does now, the model, the time taken and the tokens sent and
received. The line is written once, when the response ends, with how it ended.
"""

import asyncio
import shutil
import time

from core import config, ui
from core.extensions import UNSET, Call, after, before, extensible

from . import markdown, tools
from . import input as box
from .tools import Step

SHINE = (3, 12, 10)  # of the light that runs over what the model does now: characters from its middle to its edge,
# characters it moves in a second, and characters of rest between two runs
ENDS = {  # how a response ended, and with "Paused" where one stands still
    "Done": ("✔", "primary"),
    "Interrupted": ("■", "primary"),
    "Failed": ("▲", "error"),
    "Paused": ("‖", "primary"),
}
BEAT = 1.6  # seconds of a heartbeat, the glow of a running step: two beats in its first half, then rest
ICONS = {True: ("⬢", "success"), False: ("⬢", "error"), None: ("⬢", "blue")}  # how a step ended; None: it goes on
SLOW = 10  # seconds from which a step's time is shown


steps: list[Step] = []  # the ones that run
together = [0, 0]  # the steps that were started together: how many they are, and how many of them are written
reply = ""  # of the reply that is arriving, what is not written yet
partial = False  # whether a reply is arriving
fenced = False  # whether what is written of it ends inside a code block
doing = ""  # what the model does now, such as "Thinking"; empty while it waits for its steps
tail = "blank"  # how the output ends: with a "blank" line, a "step", a "reply" that goes on, or something "other"
model = ""
started = 0.0
held = 0.0  # when the response came to stand still, as paused: that time is not counted
tokens = [0, 0, 0]  # in this response: requests to the model, tokens sent, tokens received
ticker: asyncio.Task | None = None


def short(count: int) -> str:
    return f"{count // 1000}k" if count >= 1000 else str(count)


def span(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}m {seconds}s" if minutes else f"{seconds}s"


@extensible
def tint(step: Step, text: str) -> str:
    """What is shown of a step's text, in its colors: here muted. A tool that knows what its text is colors the parts."""
    return ui.paint(text, "muted")


def lit(color: str, light: float) -> str:
    """The SGR codes of a color of `ui.COLORS`, moved toward white by `light`, 0 to 1."""
    return "38;2;" + ";".join(str(round(part + (255 - part) * light)) for part in map(int, ui.COLORS[color].split(";")[2:]))


@extensible
def shine(text: str, now: float) -> str:
    """Text in bold highlight with a light running over it from left to right, as over metal: strongest in its middle."""
    reach, speed, rest = SHINE
    at = now * speed % (len(text) + 2 * reach + rest) - reach  # the middle of the light: it comes in, leaves, and rests
    return "".join(ui.paint(char, lit("highlight", max(0, 1 - abs(index - at) / reach)), bold=True) for index, char in enumerate(text))


@extensible
def glow(now: float) -> str:
    """The mark of a step that runs: the hexagon in blue, lit toward white and fading back, twice and then at rest."""
    beat = now % BEAT / BEAT * 4  # the first two quarters are the beats
    light = 0.6 * (1 - beat % 1) ** 2 if beat < 2 else 0  # lit at once, most of the way to white, fading ever slower
    return ui.paint("⬢", lit("blue", light))


@extensible
def row(step: Step, width: int) -> str:
    """A step as one row: its state, its text as `tint` colors it, and at the end of the row its time once that is SLOW.

    A text with no room for all of it ends in `…`.
    """
    now = time.monotonic()
    icon = glow(now) if step.took is None else ui.paint(*ICONS[step.ok])
    took = now - step.began if step.took is None else step.took
    clock = span(took) if took >= SLOW else ""
    room = max(1, width - 2 - (len(clock) + 2) * bool(clock))
    text = step.text if box.cells(step.text) <= room else step.text[: room - 1] + "…"
    return f"{icon} {tint(step, text)}" + (" " * (room - box.cells(text) + 2) + ui.paint(clock, "muted")) * bool(clock)


def width() -> int:
    return max(1, shutil.get_terminal_size().columns - 2)  # a column of padding on each side


@extensible
def line(text: str, final: bool = False) -> str:
    """The line of the response: `text` is what the model does now, with a light running over it, or with `final`
    how the response ended, behind the mark of that end in `ENDS`, and the time of day when it did."""
    if final or text in ENDS:
        icon, color = ENDS.get(text, ("✻", "highlight"))
        head = ui.paint(f"{icon} {text}", color, bold=True)
    else:
        head = shine(text + "...", time.monotonic())
    facts = [time.strftime("%H:%M") * final, model, span((held if doing in ENDS else time.monotonic()) - started)]
    facts += [f"↻{tokens[0]}" * bool(tokens[0]), f"↑{short(tokens[1])} ↓{short(tokens[2])}" * any(tokens[1:])]
    return f"{head} {ui.paint(' '.join(filter(None, facts)), 'muted')}"


@extensible
def rows() -> list[str]:
    """What still changes, as lines: the running steps, the arriving reply, and last the line of the response."""
    if not ticker:
        return []
    lines = [bracket(together[1] + at) + row(step, width()) for at, step in enumerate(steps)]
    lines += [""] * bool(steps and reply) + render(reply) * bool(reply)
    apart = tail != "blank" and not (steps and tail == "step") and tail != "reply"  # no gap between steps, none in a reply
    return [""] * apart + lines + [""] * bool(lines) + [line(doing or "Working")]


def update() -> None:
    """Draw what changes again; of more than the terminal has room for, the end."""
    box.live[:] = rows()[-max(3, shutil.get_terminal_size().lines - 12) :]
    if box.boxes:
        box.draw(box.boxes[-1])


def render(text: str) -> list[str]:
    """Part of a reply as rows, as it reads behind what is written of the reply."""
    return [*markdown.render("```\n" * fenced + text, width())]


def put(lines: list[str], kind: str) -> None:
    """Write rows that are whole as output; `kind` is what `tail` is after them. A "blank" line ends a reply."""
    global tail
    apart = tail not in ("blank", "reply") and (kind, tail) != ("step", "step")
    tail = kind
    box.live[:] = rows()  # as it is under the new rows: the output draws it
    ui.write("\n" * apart + "\n".join(lines + [""] * (kind == "blank")))
    tail = kind


def flow() -> None:
    """Write what is whole of the arriving reply: its lines that ended, but no empty lines at the end,
    which the end of the reply drops, and no rows of a table, whose columns depend on the rows to come."""
    global reply, fenced
    lines = reply.split("\n")[:-1]
    inside = fenced ^ sum(line.lstrip().startswith("```") for line in lines) % 2 == 1
    while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("|") and not inside):
        lines.pop()
    if lines:
        text = "\n".join(lines)
        rows, reply, fenced = render(text), reply[len(text) + 1 :], inside
        put(rows, "reply")


@before("core.ui.write")
def wrote(call: Call) -> None:
    global tail
    if call.result is UNSET:  # it reaches the screen
        tail = "blank" if not "".join(call.args[:1]).strip("\n") or call.args[0].endswith("\n") else "other"


@after("extensions.input.echo")
def echoed(call: Call) -> None:
    global tail
    tail = "blank"  # an input in the scrollback has an empty line under it


async def animate() -> None:
    while True:
        await asyncio.sleep(0.1)
        flow()
        update()


@extensible
def begin() -> None:
    """A response starts, by the model in use, and its clock runs."""
    global ticker, model, started
    model, started, tokens[:] = config.load().get("model", "").rpartition("/")[2], time.monotonic(), [0, 0, 0]
    ticker = asyncio.create_task(animate())


@extensible
def state(text: str) -> None:
    """Say what the model does now, such as "Thinking"; nothing with an empty text."""
    global doing, started, held
    now = time.monotonic()
    started += (now - held) * (doing in ENDS)  # the clock stood still meanwhile
    doing, held = text, now
    update()


@extensible
def stream(text: str) -> None:
    """A piece of a reply arrived. It is written or drawn with the next redraw, so at most ten times a second."""
    global doing, reply, partial
    doing, reply = "Writing", reply + (text if partial else text.lstrip())
    partial = bool(reply)


@extensible
def count(usage: dict) -> None:
    """A request to the model was answered: count it, and the tokens the provider counted for it."""
    tokens[0] += 1
    tokens[1] += usage.get("prompt_tokens", 0)
    tokens[2] += usage.get("completion_tokens", 0)


@extensible
def say(text: str) -> None:
    """A reply of the model is over: write it, or what is not written of the one that arrived."""
    global reply, partial, fenced
    rest = (reply if partial else text).strip()
    rows = render(rest) if rest else []  # nothing is left of a reply that `flow` wrote to its end
    reply, partial, fenced = "", False, False
    put(rows, "blank")


@extensible
def start(step: Step) -> None:
    """A step runs from now on."""
    steps.append(step)
    update()


@extensible
def group(count: int) -> None:
    """The next `count` steps run at the same time: a bracket holds their rows together."""
    together[:] = [count, 0]


def bracket(at: int) -> str:
    """The piece of the bracket beside the row at this place in the group; nothing beside a step that runs alone.

    It stands in the column of padding in front of the row, which the backspace gives up.
    """
    if together[0] < 2:
        return ""
    return "\b" + ui.paint("┌" if at == 0 else "└" if at == together[0] - 1 else "│", "muted")


@extensible
def finish(step: Step, ok: bool | None) -> None:
    """A step ended, well or not, and is written; with None it is left going on."""
    steps.remove(step)
    put([bracket(together[1]) + row(step, width())], "step")
    together[1] += 1


@extensible
def end(outcome: str = "Done") -> None:
    """The response is over: its line is written with how it ended, under the steps that still ran."""
    global ticker
    if not ticker:
        return
    state("")
    ticker.cancel()
    for step in steps[:]:  # cut short
        tools.finish(step, False)
    ticker = None
    if partial:  # a reply that was cut off stays as far as it came
        say("")
    put([line(outcome, final=True)], "other")


@before("extensions.agent.turn", order=1000)  # behind all that may refuse the turn
def began(call: Call) -> None:
    begin()


@after("extensions.agent.turn", order=-1)  # ahead of what writes behind the response
def ended(call: Call) -> None:
    failed = "Interrupted" if isinstance(call.exception, asyncio.CancelledError) else "Failed"
    end(failed if call.exception else "Done")


@after("extensions.tools.start")
def started(call: Call) -> None:
    if ticker:
        start(call.result)


SHOWN = {"agent.state": state, "agent.stream": stream, "agent.count": count, "agent.say": say, "tools.group": group, "tools.finish": finish}
for target, show in SHOWN.items():  # what the agent and its tools tell is shown, of a response that began
    after(f"extensions.{target}")(lambda call, show=show: ticker and show(*call.args, **call.kwargs))
