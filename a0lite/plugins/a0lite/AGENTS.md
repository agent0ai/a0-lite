# Bundled plugins DOX

## Purpose

The plugins A0 Lite ships with, under the author `a0lite`: features that work like any bundled extension and can be turned off with `/plugins`.

## Ownership

| Plugin | Files in its `extensions/` | Owns |
| --- | --- | --- |
| `acp` | `acp.py` | `acp`: A0 Lite as an agent of the Agent Client Protocol: the router a client starts and the worker of each session |
| `codex` | `codex.py` | A ChatGPT subscription as a provider: the sign-in, its tokens, the Responses API of Codex |
| `goal` | `goal.py`, and `prompts/goal.md` | `/goal`: an objective the agent is asked about after every turn until it rests |
| `transcript` | `transcript.py` | `/transcript`: the whole conversation with tool calls and results |
| `image` | `image.py` | `/image`: show the model an image file |
| `status` | `statusline.py`, `title.py`, `cache.py` | `/statusline`: which status items are shown and in what order; `/title`: a name for the chat; the prompt cache share, in `/context` and as a status item that is off |
| `update` | `update.py` | `/update`: a newer A0 Lite is looked for in the background, offered at the next start and installed |

## Local Contracts

- The rules of [../AGENTS.md](../AGENTS.md) and of [../../extensions/AGENTS.md](../../extensions/AGENTS.md) apply. A plugin here imports bundled extensions (`from extensions import agent`) and its own siblings (`from . import sibling`), never another plugin without naming it in `dependencies`.
- A feature belongs here, not in `extensions/`, when A0 Lite is complete without it and no bundled extension imports it. `wait.py` stays an extension for that reason: the terminal tool tells the model of it.
- A hook target in here is `plugins.a0lite.<plugin>.extensions.<file>.<function>`.
- What a plugin needs in the config it brings itself, as `codex` does, never the bundled `config.json`.
- Each plugin has a `plugin.json` with `name`, `title`, `description`, `version` and `a0lite`.

### ACP (`acp/extensions/acp.py`)

- `a0lite acp` is an agent of the Agent Client Protocol, version 1: JSON-RPC, one object a line, on standard input and output. A client starts it: an editor, or an orchestrator such as Spynel (custom ACP command `a0lite`, argument `acp`). On a terminal the command refuses.
- A0 Lite holds one chat per process, so the process the client started is only the router, and every ACP session is a worker of its own, `a0lite acp worker [chat id]`, started in the session's `cwd`. Sessions therefore run side by side, each with its own config roots, shell and model. The session id is the chat id.
- The router (`serve`, `route`) answers `initialize` itself (`initialize(params)`), starts a worker for `session/new` and `session/resume` (`worker`), and passes every other message on to the worker its `sessionId` names; one for a session without a worker is answered with an error. It never reads what a worker sends back: those lines go to the client as they are. When the client closes standard input it closes the workers' and waits for them.
- Router and worker talk over the worker's session socket (`extensions/session.py`): the router sends `{"type": "acp", "message": <the client's JSON-RPC object>}`, and the worker replies with JSON-RPC objects for the client. A worker writes its chat id as its one line of standard output, which the router waits for before it connects, and lives until its standard input closes.
- Standard output is the protocol's. Router and worker point file descriptor 1 at standard error as soon as they have what they need of it, so nothing that is printed, by them or by what they start, reaches the client.
- A worker (`work`) is a session without a terminal: `core.config.readonly` is set, so what the client sets is the session's and never saved; the chat is new or loaded, `core.kernel.start` makes it listen, and from the first `acp` message on `client` is the way to the ACP client. Its methods are in `METHODS`, each `@extensible` and given the request's `params`: `opened` (`session/new`, `session/resume`), `set_option`, `prompt`, `cancel`. An extension that wants more of a request, such as the `mcpServers` of `session/new`, extends the method; one that adds a method puts it into `METHODS`.
- `prompt` joins the text and the links of the prompt and hands it on as a session does: a message to `kernel.answer`, a line that starts with `/` to `kernel.attempt` as a command, whose output is the reply. It returns `end_turn`, or `cancelled` when `cancel` interrupted the turn. What fails is the error of the request (`strict` lets `kernel.attempt` raise in a worker). One prompt at a time per session.
- The turn is told as it happens, in place of being drawn (`@before` the functions of `progress.py`, which they replace in a worker): a piece of a reply is an `agent_message_chunk`, a step a `tool_call` with status `in_progress` and then a `tool_call_update` with `completed` or `failed`. What else a turn writes goes to standard error.
- The model is the session config option `model`, of category `model`: `<provider>/<model id>`, the provider up to the first slash, so `openrouter/openai/gpt-5` is the model `openai/gpt-5` of `openrouter`. `set_option` sets provider and model for the worker alone. Only the current value is offered as a choice; any model of a known provider is accepted. A worker that is started again has the user's model until the client sets its own, which it does after `session/resume`.
- Not there: the client's file system and terminal (A0 Lite works in its own shell), permission requests (it asks for none), MCP servers, history sent again on `session/load` (so only `session/resume` is offered), images. Nobody can be asked in a worker, so a command takes arguments or reports, as from a shell without a terminal.
- A worker that ends by itself, as on `/reload` or `/exit`, takes its session with it: the router forgets it, and a request it had not answered stays open. Workers are not stopped while the client runs, also when their session rests.

### ChatGPT subscription (`codex/extensions/codex.py`)

- A provider with `"api": "codex"` is served by a ChatGPT subscription; the plugin brings the provider `codex` itself (`PRESET`, at `https://chatgpt.com/backend-api/codex` with `"key": ""`): `preset` puts it under what `core.config.load` returns, so the config can still change it and it is gone with the plugin. The backend is the one the Codex command line uses and is not a documented API: `CLIENT` is that command line's client id.
- Sign-in: choosing the provider in the `/provider` dialog runs `login()`, the device code flow. A dialog shows the address to open and the code to enter there, and closes by itself once the user has signed in; after `VALID` (15 minutes) it says that the code is no longer valid. Esc leaves it and the provider is not chosen. With a sign-in already there the dialog asks first whether to keep it. `provider codex` by name does not sign in.
- Tokens: `CODEX_ACCESS_TOKEN` and `CODEX_REFRESH_TOKEN` in the `.env` of the closest config root, written by `grant(values)`. They are read from the files on every request, not from the environment, so a token another session renewed is the one used.
- `sign` (`@before` of `llm.fetch`) puts the access token, its account id and `session-id`, the id of the chat, into the provider's `headers`. The backend caches the prompt only for requests that name the same session. An access token that runs out within a minute is renewed first. Without tokens, or when renewing is refused, the request fails with `SIGN_IN`.
- Models come from `GET /models?client_version=<VERSION>`, by `slug`.
- `responses` is the API (`llm.APIS["codex"]`): `POST /responses`, streamed, with `store: false`. System messages go as `instructions`, the rest as input items (`items`): messages with `input_text`, `output_text` and `input_image` parts, tool calls as `function_call`, results as `function_call_output`; tools go flat, without the `function` level. The provider's `body` is merged last, such as `{"reasoning": {"effort": "high"}}`.
- Reasoning: since nothing is stored at the backend, the reasoning of a reply comes back encrypted (`include: ["reasoning.encrypted_content"]`) and is sent again ahead of that reply's tool calls. It is kept in `thoughts` by the id of the reply's first call, in memory only, so messages stay plain chat-completions messages that any other provider takes; after a reload or in a resumed chat the earlier calls go without it.

### Goal (`goal/extensions/goal.py`)

- A chat has at most one goal, kept in its `meta` as `goal`: `{"text": ..., "state": ...}`, saved and resumed with the chat. The state is `active`, `paused`, `finished` or `failed`; `goal()` returns it, empty without one, and `put(state)` sets it.
- `goal <text>` sets a goal and makes it active. `goal pause`, `finish` and `fail` let it rest in that state (`RESTS`), `goal resume` makes it active again, `goal clear` takes it away, `goal edit` puts `/goal <text>` into the session's input box to be changed, `goal limit <rounds>` saves `goal.limit` to the config, and `goal` alone writes the goal and its state. A whole argument that is one of these words (`WORDS`) is the word; anything else is the text of a new goal. Without a goal the words raise. The agent rests its own goal from its shell with the same command.
- While the goal is active, `ask()` has the agent answer `config.prompt("goal")`, its `{goal}` replaced by the text, after every turn that ends: a round, written as `Goal round 3`. It asks nothing while a message is being answered, a wait runs, or messages of `steer.py` wait or are queued, which come first.
- The goal is paused, with a line saying why, after `limit()` rounds in a row (`LIMIT`, 50, or `goal.limit` in the config) and after `STALLED` (2) rounds in a row that were answered without a tool call. A turn that is interrupted or fails pauses it too. Setting or resuming a goal starts the count again.
- It adds `◎ <start of the text>` to the status, with the state in brackets unless it is active.

### Transcript (`transcript/extensions/transcript.py`)

- `text()` is the conversation in full, without the system prompt: each message under a heading in plain words (`User`, `Assistant`, `Tool call: <name>` with its arguments one per line, `Tool result`), so it reads as text when copied. User messages are in `primary`, the model's in `highlight`, tool calls and results in `muted`; nothing is shortened or rendered as markdown.
- `/transcript` in a session clears the screen and writes it into the scrollback without recording it, with a dialog under it that any key leaves; then the chat is drawn again (`chat.redraw`). While it is open (`viewing`) the screen takes the conversation only: every message that joins it (`agent.keep`) is written under the transcript, and what a running turn writes meanwhile (`input.show`, `input.echo`, the rows of `progress.rows`) is held back, recorded as ever and drawn with the chat afterwards. Asked from outside (`a0lite --session=<id> transcript`, or with `A0LITE_SESSION`), it writes the text as the command's output and leaves the session's screen alone; a plain `a0lite transcript` has no conversation to show.

### Image (`image/extensions/image.py`)

- `image <path>` attaches an image file (the types of `paste.IMAGES`) for the model with `agent.attach`: a line of text naming the path, then the image. Typed by the user it goes with the next message; called by the agent from its shell it arrives behind the tool result. A relative path is relative to the working directory of the session, not of the shell that calls.

### Status line (`status/extensions/statusline.py`)

- The default order of the status items is that of their `order`: `model` (0), `context` (1), `cwd` (2), `title` (3), `goal` (4), `wait` (5), `cache` (6). An item that is `off` by itself, as `cache` is, starts under the line.
- Config: `status` holds `order`, the names of the shown items in their order, and `off`, the names of those not shown. `arranged()` applies it to the items there are: an item the config does not name is shown, behind the ordered ones, or is off when its `Item` says `off`. It extends `extensions.input.visible`; `status()` itself keeps every item.
- While the dialog is open its rows are `draft`, which `arranged()` returns in place of the saved arrangement, and every move calls `input.refresh()`: the status above the dialog shows the line as it would be saved. Leaving the dialog brings back the saved one.
- `statusline` opens a dialog listing the items by title, each shown one with its position, then a line as wide as the list, in `muted` as it is not an item, then those turned off. The entries are composed here, position and line included; the list gets them as plain texts. While a filter is typed, Left and Right move in it instead. Left and Right carry the highlighted item up and down, across the line too; the line does not move. Enter saves the arrangement to the config, Escape leaves it as it was. Where the user cannot be asked the command writes the arrangement. `statusline <item> ...` saves the named items as the ones shown, in that order, turns the others off and writes the arrangement; a name that is no item is an error.

### Title (`status/extensions/title.py`)

- `title <text>` names the current chat: the text is kept as `title` in the chat's `meta` and saved with it; a chat not on disk yet is not written for it. `title` alone opens a dialog with the current title to edit, as `model` and `provider` ask for theirs; where the user cannot be asked, or when the dialog is left or changes nothing, it writes the current one. Outside a session there is no chat and it fails.
- The status shows it as `T <title>` with a bold `T`, behind the working directory. A status item that styles part of itself adds to the style of the row, `STYLE["hint"]`, and restores it afterwards: bold is switched off with code `22`, which also ends the dimming, so the hint style follows it.

### Cache (`status/extensions/cache.py`)

- The status item `cache`, off until the user turns it on in `/statusline`, shows `↺ 97%`: of the tokens the provider had already seen of this conversation, the share it took from its prompt cache, over all requests since the conversation began. It is empty until a second request was counted, and for a provider that does not report its cache.
- `count` runs behind every `llm.complete`. A request is measured against `seen`, the prompt tokens of the request before it: only what a provider was sent can be cached, so the reply it wrote and what is new in a request are no miss, and the first request counts nothing. The cached tokens are `usage.prompt_tokens_details.cached_tokens`, or `usage.prompt_cache_hit_tokens`.
- `/context` gets two lines more (`@after` of `compact.report`), under an empty one and `Prompt cache hits, of the tokens the provider had seen before:`: `Last request` and `Conversation`, each as the share, the tokens from the cache and the tokens seen before, `97% 41k of 42k`. Nothing is added while nothing is counted.
- The count starts again with a new or loaded chat and with a compaction (`agent.restart`), where the conversation and its cache begin anew. It is not kept on disk. A change of model is not a reset: what the new model has not cached shows as the miss it is.

### Update (`update/extensions/update.py`)

- `kind()` says how this A0 Lite was installed, from where it runs: `script` when the installation is `~/.a0lite/app`, as `install.sh` leaves it; `pypi` inside a Python environment (`site-packages`); empty for anything else, a checkout, which git updates and which is never offered an update.
- `latest()` is the newest release as a dict with `version`, and `notice` when the release has a text for the user. For `script` it is `releases/latest/download/release.json` of the repository (`REPO`), one request; for `pypi` the version PyPI names.
- `look()` asks for it and keeps it in `~/.a0lite/update.json` as `release`, with `checked`, the time. The file also holds `skip`, a version the user does not want offered. It is no setting, so it is not in `config.json`.
- A start (`started`, behind `core.kernel.start`, only where the user can be asked) uses what the last look found and never waits for the network: when that release is newer than `core.VERSION` and not skipped, it is offered, or installed at once in the mode `auto`. Then, when the last look is older than `EVERY` (a day), a thread looks again for the next start; a look that fails says nothing.
- `mode()` is `update` in the config: `ask` (the default), `auto` or `off`; a checkout is always `off`.
- `offer(found)` is the dialog: in bold `A0 Lite update available: v<this> -> v<new>`, the notice when there is one, and `Update now?`, over `Update`, `Not now`, `Skip this version`, which keeps that version as `skip`, and `Turn update checks off`, which saves the mode `off`. Esc is `Not now`.
- `update()` looks again, so the newest release is the one installed and those between are skipped, and runs `install(version)`: the `install.sh` of the tag `v<version>` (`RAW`), fed to `sh` with `A0LITE_VERSION`, `A0LITE_HOME`, the folder of the launcher as `A0LITE_BIN`, and the installer's uv on `PATH`. The installer of the new release does all the work, so what an update needs is decided by the release, not by the version that is running. Its output is shown only when it fails. In a session A0 Lite then reloads into the new version and the chat goes on. For `pypi` it writes the command to run instead.
- `update` looks and, when there is a newer release, opens the dialog; where the user cannot be asked, and as `update check`, it writes what there is and how to install it. `update -y` installs without asking. `update ask | auto | off` saves the mode.

## Verification

- `uv run python -m unittest discover -t . tests`, from the repository
