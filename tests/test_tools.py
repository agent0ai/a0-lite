"""Tool calls with and without function calling, and the terminal tool in a real shell."""

import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from core import config, extensions, paths

CALL = {"name": "shout", "arguments": {"text": "hi"}}


class Model(BaseHTTPRequestHandler):
    """A chat-completions endpoint that calls the tool `shout` once and then repeats its result.

    The model `plain` turns the `tools` field down and reads the tools from the system prompt instead.
    """

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = body["messages"][-1]
        if body["model"] == "plain" and "tools" in body:
            return self.answer("this model does not support tools", 400)
        if last["role"] == "tool" or last["content"].startswith("<tool_response>"):
            deltas = [{"content": "it said " + last["content"]}]
        elif "tools" in body:
            pieces = ('{"text"', ': "hi"}')
            deltas = [{"content": "\n\n"}]  # as some models send ahead of a call; it is not a reply
            deltas.append({"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "shout", "arguments": pieces[0]}}]})
            deltas.append({"tool_calls": [{"index": 0, "function": {"arguments": pieces[1]}}]})
        else:
            assert "<tools>" in body["messages"][0]["content"]
            deltas = [{"content": text} for text in ("On it. <tool", f"_call>\n{json.dumps(CALL)}\n</tool_call>")]
        self.answer("".join(f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\n" for delta in deltas))

    def answer(self, text: str, status: int = 200):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(text.encode())

    def log_message(self, *args):
        pass


class ToolsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(paths, "HOME", self.home / ".a0lite"))
        self.enterContext(mock.patch.object(config, "layers", None))  # a process that has read no config yet
        self.enterContext(mock.patch.dict(sys.modules))
        self.addCleanup(extensions._before.clear)
        self.addCleanup(extensions._after.clear)
        self.addCleanup(extensions._wrap.clear)
        self.addCleanup(os.chdir, os.getcwd())
        paths.personal().mkdir(parents=True)
        os.chdir(self.home)
        extensions.load()
        import extensions.agent as agent
        import extensions.terminal as terminal
        import extensions.tools as tools

        self.agent, self.config, self.terminal, self.tools = agent, config, terminal, tools
        self.addCleanup(terminal.close)
        self.written = []
        extensions.before("core.ui.write")(lambda call: setattr(call, "result", self.written.append(call.args[:1])))

    async def test_model_calls_a_tool_by_function_calling_or_in_text(self):
        server = HTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        self.config.save({"provider": "test", "providers": {"test": {"url": url, "key": ""}}})

        schema = {"type": "object", "properties": {"text": {"type": "string"}}}

        @self.tools.tool("shout", "Say it loud", schema)
        async def shout(text: str) -> str:
            return text.upper()

        for model in ("native", "plain"):
            self.config.save({"model": model})
            self.agent.messages.clear()
            self.written.clear()
            await self.agent.turn("go")
            system, user, call, result, answer = self.agent.messages
            self.assertEqual(json.loads(call["tool_calls"][0]["function"]["arguments"]), {"text": "hi"})
            self.assertEqual(result["content"], "HI")
            self.assertEqual(result["tool_call_id"], call["tool_calls"][0]["id"])
            self.assertTrue(answer["content"].endswith("HI\n</tool_response>" if model == "plain" else "HI"))
            self.assertEqual(call["content"], "On it." if model == "plain" else "")
            turn = "\n".join(text for (text,) in self.written)  # replies and steps as they come, then the line
            self.assertRegex(turn, rf"^\n?(On it\.\n\n)?⬢ hi\n\nit said [^✔]*\n\n✔ Done \d\d:\d\d {model} 0s ↻2$")
        self.agent.messages.clear()
        self.written.clear()
        replies = [ConnectionResetError("reset"), {"role": "assistant", "content": "Whole."}]

        async def breaking(messages, on_text, tools):  # a reply that breaks off is asked for again, whole
            if isinstance(replies[0], Exception):
                on_text("Half")
                raise replies.pop(0)
            return replies.pop(0)

        with mock.patch.object(self.agent.llm, "complete", breaking):
            await self.agent.turn("go")
        self.assertEqual([message["content"] for message in self.agent.messages[1:]], ["go", "Whole."])
        self.assertRegex("\n".join(text for (text,) in self.written), r"Half\n\n.*reset\. Trying again.*\n\nWhole\.\n")
        import extensions.tooltext as tooltext

        loose = tooltext.read({"content": '<tool_call>{"name": "shout", "text": "hi"}</tool_call>'})["tool_calls"][0]
        self.assertEqual(json.loads(loose["function"]["arguments"]), {"text": "hi"})
        self.assertIn("Unknown tool", await self.tools.run({"function": {"name": "none", "arguments": ""}}))

    async def test_a_call_that_is_cut_off_or_returns_too_much_still_has_a_result(self):
        @self.tools.tool("wait", "Wait", {"type": "object", "properties": {}})
        async def wait() -> str:
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                raise asyncio.CancelledError("so far") from None

        @self.tools.tool("much", "Say much", {"type": "object", "properties": {}})
        async def much() -> str:
            return "a" * self.tools.LIMIT + "b" * self.tools.LIMIT

        running = asyncio.create_task(self.tools.run({"function": {"name": "wait", "arguments": ""}}))
        await asyncio.sleep(0)
        running.cancel()
        self.assertEqual(await running, "so far\n" + self.tools.INTERRUPTED)
        result = await self.tools.run({"function": {"name": "much", "arguments": ""}})
        self.assertRegex(result, r"^a{%d}\n\[.*shortened.*\]\nb{%d}$" % (self.tools.LIMIT // 2, self.tools.LIMIT // 2))

    async def test_terminal_keeps_its_session_and_hands_control_back(self):
        async def run(**arguments) -> str:
            result = await self.terminal.terminal(**arguments)
            states.append(getattr(result, "ok", True))
            return getattr(result, "text", result)

        states = []
        self.assertEqual(await run(command="cd /tmp\nX=5"), "[no output]")
        self.assertEqual(await run(command="pwd; echo $X; printf 'no line break'"), "/tmp\n5\nno line break")
        self.assertIn("unexpected EOF", await run(command="echo 'never closed"))
        self.assertTrue((await run(command="ls /nowhere")).endswith("[exit code 2]"))
        self.assertEqual(await run(command="cat <<'END'\n$HOME \"quoted\"\nEND"), '$HOME "quoted"')
        with mock.patch.dict(self.terminal.TIMES, run=(1, 1, 2, 0.2), wait=(1, 1, 2, 0.2)):
            asked = await run(command="read -p 'Continue? ' answer; echo got $answer")
            self.assertTrue(asked.startswith("Continue? \n[It seems to wait"), asked)
            self.assertIn("still running", await run(command="echo other"))
            self.assertEqual(await run(input="yes"), "got yes")
            self.assertIn("No output for 1 seconds", await run(command="sleep 1.5; echo late"))
            self.assertEqual(await run(), "late")
            self.assertEqual(await run(), "[Nothing is running in this session.]")
            import extensions.wait as wait

            answer = mock.patch.object(wait.kernel, "answer", mock.AsyncMock())
            with mock.patch.object(wait.chat, "meta", {"id": "x"}), mock.patch.object(wait.agent, "note"), answer as answered:
                self.assertIn("No output", await run(command="sleep 1.5; echo late; false", session=3))
                self.assertRaisesRegex(ValueError, "Nothing is running in terminal session 4", wait.wait, "5 3 4")
                wait.wait("5 3")  # the wait ends with the command, long before its minutes
                await wait.timer
                self.assertIn("session 3 finished with exit code 1", answered.call_args.args[0])
            self.assertEqual(await run(session=3), "late\n[exit code 1]")  # ended between calls, its output is still handed over
        self.assertIn("exited with code 3", await run(command="exit 3"))
        self.assertEqual(states[5:], [None, False, True, None, True, True, None, False, False])  # from the question on
        self.assertEqual(self.tools.title("terminal", {"command": "a", "session": 2}), "a")
        self.assertEqual(self.tools.title("terminal", {"reset": True}), "terminal")
        self.assertEqual(await run(command="echo $X", session=1), "[no output]")
        self.assertEqual(await run(command="echo $X"), "[no output]")
        self.assertEqual(await run(reset=True), "[The session was reset.]")

    async def test_messages_entered_during_an_answer_wait_or_queue_and_move_by_key(self):
        import extensions.input as box
        import extensions.steer as steer
        from core import kernel

        target = box.Box()

        def enter(text: str, key: str) -> None:
            target.edit(0, len(target.text), text)
            box.press(target, key)

        with mock.patch.object(kernel, "busy", lambda: True), mock.patch.object(box, "echo") as echoed:
            enter("one", "enter"), enter("two", "tab"), enter("three", "tab")
            self.assertEqual((steer.waiting, steer.queued, target.text), (["one"], ["two", "three"], ""))
            self.assertEqual(box.notes(), [steer.LISTS[0][0], " - one", steer.LISTS[1][0], " - two", " - three"])
            self.assertEqual((box.hints(box.Box("x")), box.hints(target)), (["⇥ Queue", "↵ Send", "⇧↵ Line"], ["F6 Pause", "F7 Stop", "/ Commands"]))
            enter("draft", "f5")  # a list goes back into the box whole, and is in no list then
            self.assertEqual((target.text, steer.queued), ("two\n\nthree\n\ndraft", []))
            box.press(target, "tab"), box.press(target, "f4")
            self.assertEqual((steer.waiting, steer.queued), (["one", "two\n\nthree\n\ndraft"], []))
            box.press(target, "f6")  # the turn is held where its messages join, until the key is pressed again
            joining = asyncio.create_task(self.agent.more(True))
            await asyncio.sleep(0)
            self.assertEqual((joining.done(), box.notes()[0][:6], echoed.call_count), (False, "Pauses", 0))
            box.press(target, "f6")
            joined = await joining  # the model gets each message with the note that the work goes on
            self.assertEqual(([text.split("\n\n[The user sent this while")[0] for text in joined], steer.waiting), (["one", "two\n\nthree\n\ndraft"], []))
            self.assertEqual(([text.endswith("asks you to.]") for text in joined], echoed.call_args_list), ([True, True], [mock.call("one"), mock.call("two\n\nthree\n\ndraft")]))
            self.assertEqual((steer.pause_now(""), bool(steer.paused)), (None, True))
            await self.agent.go_on()  # `continue` lets the paused answer go on and asks the model nothing
            self.assertEqual((steer.paused, self.agent.messages), (None, []))

        import extensions.progress as progress

        progress.begin()
        progress.state("Thinking")
        progress.say("Looking.")
        step = self.tools.start("a\n  long " + "x" * 80)
        self.assertEqual(step.text, "a long " + "x" * 80)
        step.began -= 75  # a slow step shows its time, which takes room from the text
        progress.count({"prompt_tokens": 2300, "completion_tokens": 40})
        self.tools.finish(step, False)
        progress.state("Paused")
        progress.started, progress.held = progress.started - 50, progress.held - 50  # as if paused for 50 seconds: not counted
        progress.state("Thinking")
        progress.stream("\nOne\n\n```\ncode\n\n| a | b |\nmore\n```\n| a | b |\n|---|---|\n| 1 ")
        progress.flow()  # what is whole is written: not the table that may grow
        self.assertRegex("\n".join(progress.rows()), r"^a +b\n━+ +━+\n1 *\n\nWriting\.\.\. 0s ↻1 ↑2k ↓40$")
        progress.end("Interrupted")
        written = "\n".join(text for text, *_ in self.written[-5:])
        code = r"One\n\n  code\n  ?\n  \| a \| b \|\n  more"
        self.assertRegex(written, rf"^Looking\.\n\n⬢ a long x+…  1m 15s\n\n{code}\na +b\n━+ +━+\n1 *\n\n■ Interrupted \d\d:\d\d 0s ↻1 ↑2k ↓40$")
        self.assertEqual((progress.rows(), progress.steps), ([], []))
        progress.stream("Whole.\n\n")
        progress.flow()
        progress.say("")  # a reply written to its end leaves one empty line, not a row of its own
        self.assertEqual(self.written[-1][0], "")
        for command in (steer.stop_now, steer.pause_now):
            self.assertRaisesRegex(RuntimeError, "No message is being answered", command, "")
        self.assertRaisesRegex(ValueError, "inside a session", steer.message, "cold")  # there is no chat
        with mock.patch.dict(steer.chat.meta, id="x"), mock.patch.object(steer, "send", mock.AsyncMock()) as sent:
            self.assertRaisesRegex(ValueError, "Usage", steer.message, "--queue ")
            with mock.patch.object(kernel, "busy", lambda: True):
                steer.message("3 degrees")  # during an answer it joins the turn, or waits for its end
                steer.message("--queue 1 degree")
            self.assertEqual(steer.take(steer.waiting), [steer.OUTSIDE + "3 degrees"])
            self.assertEqual(steer.take(steer.queued), [steer.OUTSIDE + "1 degree"])
            steer.message("2 degrees")  # otherwise it starts one
            await asyncio.sleep(0)
            sent.assert_awaited_once_with(steer.OUTSIDE + "2 degrees")

    async def test_markdown_becomes_rows(self):
        import extensions.markdown as markdown

        text = "# Title\n**bold** and `code`, a_b stays\n- one two three\n```\nx = 1\n```\n| A | B |\n|---|---|\n| 1 | long words here |"
        self.assertEqual(
            list(markdown.render(text, 40)),
            ["Title", "bold and code, a_b stays", "• one two three", "  x = 1", "A  B", "━  ━━━━━━━━━━━━━━━", "1  long words here"],
        )
        self.assertEqual(markdown.render("- one two three", 10), ("• one two", "  three"))
        narrow = markdown.render("| Name | Words |\n|---|---|\n| first | " + "word " * 6 + "|", 15)  # no room for columns
        self.assertEqual(narrow[:3], ("Name   first", "Words  word", "       word"))

    async def test_transcript_names_every_part(self):
        import extensions.agent as agent
        import plugins.a0lite.transcript.extensions.transcript as transcript

        call = {"id": "c1", "type": "function", "function": {"name": "terminal", "arguments": '{"command": "ls"}'}}
        agent.messages[:] = [
            {"role": "system", "content": "hidden"},
            {"role": "user", "content": "list"},
            {"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "c1", "content": "a\nb"},
            {"role": "assistant", "content": "Two files."},
        ]
        shown = "User\nlist\n\nTool call: terminal\ncommand: ls\n\nTool result\na\nb\n\nAssistant\nTwo files."
        self.assertEqual(transcript.text(), shown)
        with mock.patch.object(transcript, "viewing", True), mock.patch.object(transcript, "show") as show:
            agent.keep({"role": "user", "content": "more"})  # an open transcript grows by what joins the conversation
            self.assertIsNone(transcript.box.show("a step of the turn\n"))  # and takes nothing else
        show.assert_called_once_with("\nUser\nmore")
        agent.messages.clear()

    async def test_goal_is_set_rested_and_cleared_by_one_command(self):
        import extensions.chat as chat
        import plugins.a0lite.goal.extensions.goal as goal

        chat.new()
        asked = []
        with mock.patch.object(goal, "ask", lambda: asked.append(goal.goal().get("state"))):
            goal.set_goal("pause the old cron job")  # more than the word: a text
            self.assertEqual(goal.goal(), {"text": "pause the old cron job", "state": "active"})
            goal.set_goal("finish")
            self.assertEqual(goal.describe(), "Goal finished: pause the old cron job")
            goal.set_goal("resume")
            self.assertEqual(goal.goal()["state"], "active")
            goal.set_goal("clear")
            self.assertEqual(goal.goal(), {})
            self.assertRaisesRegex(RuntimeError, "There is no goal", goal.set_goal, "pause")
            goal.set_goal("ship it")
            with mock.patch.object(self.agent.llm, "complete", mock.AsyncMock(side_effect=RuntimeError("no model"))):
                with self.assertRaisesRegex(RuntimeError, "no model"):
                    await self.agent.turn("go")
            self.assertEqual(goal.goal()["state"], "paused")  # a turn that fails is not followed by another round
            goal.set_goal("clear")
        self.agent.messages.clear()
        self.assertEqual(asked, ["active", "finished", "active", None, "active", None])
        chat.meta.clear()
