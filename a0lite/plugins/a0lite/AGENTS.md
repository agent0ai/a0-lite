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
| `image` | `image.py`, `refused.py` | `/image`: show the model an image file; images a model refuses are taken out of the conversation |
| `status` | `statusline.py`, `title.py` | The status line above the input box, its items and their look; `/statusline`: which items are shown and in what order; `/title`: a name for the chat |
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
- It adds the item `goal`, `◎ <start of the text>` with the state in brackets unless it is active, to the status line of the `status` plugin, whose `items` it extends by name; `Item` is imported where that runs, so the goal works with that plugin off.

### Transcript (`transcript/extensions/transcript.py`)

- `text()` is the conversation in full, without the system prompt: each message under a heading in plain words (`User`, `Assistant`, `Tool call: <name>` with its arguments one per line, `Tool result`), so it reads as text when copied. User messages are in `primary`, the model's in `highlight`, tool calls and results in `muted`; nothing is shortened or rendered as markdown.
- `/transcript` in a session clears the screen and writes it into the scrollback without recording it, with a dialog under it that any key leaves; then the chat is drawn again (`chat.redraw`). While it is open (`viewing`) the screen takes the conversation only: every message that joins it (`agent.keep`) is written under the transcript, and what a running turn writes meanwhile (`input.show`, `input.echo`, the rows of `progress.rows`) is held back, recorded as ever and drawn with the chat afterwards. Asked from outside (`a0lite --session=<id> transcript`, or with `A0LITE_SESSION`), it writes the text as the command's output and leaves the session's screen alone; a plain `a0lite transcript` has no conversation to show.

### Image (`image/extensions/image.py`)

- `image <path>` attaches an image file (the types of `paste.IMAGES`) for the model with `agent.attach`: a line of text naming the path, then the image. Typed by the user it goes with the next message; called by the agent from its shell it arrives behind the tool result. A relative path is relative to the working directory of the session, not of the shell that calls.

### Refused images (`image/extensions/refused.py`)

- A model that takes no images, or only a few, refuses every request of a conversation that holds one too many, so the conversation would be stuck from that image on, however it got there: pasted, dropped, or attached with `image`. `recover` (`@after` of `llm.complete`, ahead of the other extensions behind it) gets such a conversation going again.
- It acts on a request that failed because the provider turned it down (`refusal`: a `RuntimeError` that is not `llm.Unavailable`) while its messages hold images. It takes out the images of the messages since the model's last reply and sends the request again with `call.func`; when that is refused too, it takes out the older ones as well and sends it once more. The newer ones go first because that leaves the conversation as the provider has cached it, and is all a model needs that only had one image too many.
- Each image is replaced where it was by the text `REMOVED`, which tells the model that the image is gone and that it should load no more. Nothing else is added to the conversation.
- When the request is answered, the user reads how many messages lost their images, and a chat that is on disk gets the conversation without them (`agent.restart`, which keeps the file with them beside it as `messages.<n>.jsonl`).
- A request that is refused without any image as well was not refused for the images: they are put back and the first error is raised. So are they when the retry is interrupted or the provider cannot be reached. At most two further requests are sent, which matters where a provider limits failed requests per minute.

### Status line (`status/extensions/statusline.py`)

- The status line is this plugin's, whole (Zen 15): short items in rows right above the input box, which knows nothing of it and only offers the place (`input.above`). With the plugin off there is no status line.
- `items()` returns all status items by name, each an `Item(text, title, off)`: `text` is the one short line that is shown and starts with the item's mark, `title` what the item is called where items are listed, the name when it is empty, and `off` says that the item is not shown until the user turns it on. Here it holds what the bundled extensions have to show: `cwd` (the home directory as `~`), `model` (`✻ <model id>`, the id from its last `/` on), `context` (`⊞ <size>`, `compact.size()` in full thousands), `wait` (`⏳ <minutes>m` while one runs) and `cache` (`↺ 97%`, the share `extensions/cache.py` counted, off). A plugin adds its item with `@after("plugins.a0lite.status.extensions.statusline.items", order=...)` and `call.result["name"] = Item(text, "Title")`; it always sets it, empty when it has nothing to show, so the item can be listed and arranged; an empty one is not drawn. The default order is that of `items()`, then the added ones by `order`: `title` (0), `goal` (1).
- `ask` (`@before` of `input.refresh`) asks for the items and keeps the texts that are drawn, in order, as `bar`: they are asked for when the box is refreshed, not on every key. `draw` (`@after` of `input.above`) adds them as rows: an item in `STYLE["hint"]` of the input box behind its first character in `highlight`, its mark, such as `✻`, or the `~` or `/` a path starts with. `pack(texts, width)` lays them out in rows, each returned as its texts, which are drawn two spaces apart: a text is never broken, it joins the first row that still has room, so a short one can move up past a long one, and otherwise starts a new row; one wider than the terminal gets a row of its own and is cut.
- Config: `status` holds `order`, the names of the shown items in their order, and `off`, the names of those not shown. `arranged()` applies it to the items there are: an item the config does not name is shown, behind the ordered ones, or is off when its `Item` says `off`, as `cache` is; `items()` itself keeps every item.
- While the dialog is open its rows are `draft`, which `arranged()` returns in place of the saved arrangement, and every move calls `input.refresh()`: the status above the dialog shows the line as it would be saved. Leaving the dialog brings back the saved one.
- `statusline` opens a dialog listing the items by title, each shown one with its position, then a line as wide as the list, in `muted` as it is not an item, then those turned off. The entries are composed here, position and line included; the list gets them as plain texts. While a filter is typed, Left and Right move in it instead. Left and Right carry the highlighted item up and down, across the line too; the line does not move. Enter saves the arrangement to the config, Escape leaves it as it was. Where the user cannot be asked the command writes the arrangement. `statusline <item> ...` saves the named items as the ones shown, in that order, turns the others off and writes the arrangement; a name that is no item is an error.

### Title (`status/extensions/title.py`)

- `title <text>` names the current chat: the text is kept as `title` in the chat's `meta` and saved with it; a chat not on disk yet is not written for it. `title` alone opens a dialog with the current title to edit, as `model` and `provider` ask for theirs; where the user cannot be asked, or when the dialog is left or changes nothing, it writes the current one. Outside a session there is no chat and it fails.
- It adds the item `title`, `T <title>`, to `items`.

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
