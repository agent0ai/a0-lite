# Agent Zero Lite

A simple, extensible, reliable agent: the ideas of Agent Zero rebuilt on minimalism. A tiny Python kernel where everything is an extension.

## Install

```sh
curl -LsSf https://a0lite.agent-zero.ai/install.sh | sh
```

Or run `./install.sh` in a checkout to install that copy, or `uv run python -m a0lite` to run the checkout itself. Everything lands in `~/.a0lite`; the `a0lite` command in `~/.local/bin`, with `a0` as its short name unless another `a0` is already installed.

## Use

```sh
a0lite            # interactive session
a0lite help       # one command, for scripts
a0lite init       # give this directory its own config; init shared makes a .a0lite in it
a0lite info       # what applies here: config roots, plugins, skills
a0lite resume ID  # continue an earlier chat
a0lite provider   # choose the provider and its API key
a0lite model      # choose the model
a0lite reasoning  # how much the model thinks: reasoning high, reasoning default
a0lite params     # parameters sent with every request: params temperature=0.7
a0lite update     # update A0 Lite; a newer version is also offered when a session starts
a0lite sessions   # running sessions; a0lite --session=ID <command> runs a command inside one
a0lite context    # context in use and its limits; compact frees it
```

In the session, type `/` to list commands. Run `/model` once to pick a provider and model, then just type.

Your own config is in `~/.a0lite/config`, which mirrors your folders: `~/.a0lite/config/.a0lite` applies everywhere, and `init` makes one for a directory. A `.a0lite` inside a project is what the project shares; it and a project's `AGENTS.md` are used once you trust the folder. The closest config wins, and API keys stay in your global one.

`/plugins` lists the plugins and turns them on and off; `a0lite plugins install author/repo` installs one from GitHub with what it depends on, and `a0lite plugins check author/repo` shows that first.

The providers `anthropic` and `gemini` talk to Claude and Gemini over their own APIs. The provider `codex` uses a ChatGPT subscription instead of an API key: choosing it shows an address and a code to sign in with.

## Extend

Drop a Python file into any `.a0lite/extensions/` folder:

```python
from core import ui
from core.commands import command
from core.extensions import after


@command("hello", "Say hello", "hi")
def hello(args: str) -> None:
    ui.write(f"Hello {args or 'world'}")


@after("core.kernel.message")  # or @before; order=... sorts extensions on the same side
def echo(call) -> None:
    ui.write(f"You said: {call.args[0]}")
```

`AGENTS.md` describes the architecture and the rules.
