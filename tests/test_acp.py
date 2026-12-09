"""ACP: a client that starts `a0lite acp` as it would, with a model served from the test."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ENTRY = Path(__file__).resolve().parent.parent / "a0lite" / "__main__.py"


class Model(BaseHTTPRequestHandler):
    """Calls the terminal first, then says which model it is and what the terminal wrote. One asked to wait never answers."""

    waiting = threading.Event()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = body["messages"][-1]
        if last["content"] == "wait":
            return self.waiting.wait(30)
        call = {"index": 0, "id": "c1", "function": {"name": "terminal", "arguments": '{"command": "echo $A0LITE_SESSION in $PWD"}'}}
        deltas = [{"content": body["model"] + ": " + last["content"].strip()}] if last["role"] == "tool" else [{"content": "On it."}, {"tool_calls": [call]}]
        self.send_response(200)
        self.end_headers()
        self.wfile.write("".join(f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\n" for delta in deltas).encode())

    def log_message(self, *args):
        pass


class AcpTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(Model.waiting.set)
        self.config = self.home / ".a0lite/config/.a0lite/config.json"
        self.config.parent.mkdir(parents=True)
        self.settings = {"provider": "test", "model": "users", "providers": {"test": {"url": f"http://127.0.0.1:{server.server_port}", "key": ""}}}
        self.config.write_text(json.dumps(self.settings))
        (self.home / "work").mkdir()
        self.sent = 0

    def client(self) -> subprocess.Popen:
        environment = {**os.environ, "HOME": str(self.home)}
        agent = subprocess.Popen([sys.executable, str(ENTRY), "acp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment, text=True)
        self.addCleanup(agent.wait)
        self.addCleanup(agent.stdout.close)
        self.addCleanup(agent.stdin.close)
        return agent

    def send(self, agent: subprocess.Popen, method: str, **params) -> int:
        self.sent += 1
        agent.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.sent, "method": method, "params": params}) + "\n")
        agent.stdin.flush()
        return self.sent

    def answer(self, agent: subprocess.Popen, id: int) -> tuple[dict, list[dict]]:
        """The answer to a request, and the session updates that came ahead of it. Every line the agent writes is protocol."""
        updates = []
        while (message := json.loads(agent.stdout.readline())).get("id") != id:
            updates.append(message["params"])
        return message, updates

    def ask(self, agent: subprocess.Popen, method: str, **params) -> dict:
        return self.answer(agent, self.send(agent, method, **params))[0]

    def test_sessions_run_side_by_side_each_with_its_model_and_nothing_is_saved(self):
        agent = self.client()
        self.assertEqual(self.ask(agent, "initialize", protocolVersion=1)["result"]["agentCapabilities"]["sessionCapabilities"], {"resume": {}})
        one, two = (self.ask(agent, "session/new", cwd=str(self.home / folder), mcpServers=[])["result"] for folder in ("work", ""))
        self.assertEqual((one["configOptions"][0]["category"], one["configOptions"][0]["currentValue"]), ("model", "test/users"))
        one, two = one["sessionId"], two["sessionId"]
        changed = self.ask(agent, "session/set_config_option", sessionId=one, configId="model", value="test/org/other")
        self.assertEqual(changed["result"]["configOptions"][0]["currentValue"], "test/org/other")
        self.assertIn("<provider>/<model id>", self.ask(agent, "session/set_config_option", sessionId=one, configId="model", value="nobody/x")["error"]["message"])

        held = self.send(agent, "session/prompt", sessionId=two, prompt=[{"type": "text", "text": "wait"}])  # is answered while the other runs
        done, updates = self.answer(agent, self.send(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": "go"}]))
        self.assertEqual((done["result"], {update["sessionId"] for update in updates}), ({"stopReason": "end_turn"}, {one}))
        kinds = [update["update"]["sessionUpdate"] for update in updates]
        self.assertEqual(kinds, ["agent_message_chunk", "tool_call", "tool_call_update", "agent_message_chunk"])
        self.assertEqual((updates[1]["update"]["status"], updates[2]["update"]["status"]), ("in_progress", "completed"))
        self.assertEqual(updates[3]["update"]["content"]["text"], f"org/other: {one} in {self.home / 'work'}")  # its model, its folder, its session
        agent.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": two}}) + "\n")
        agent.stdin.flush()
        self.assertEqual(self.answer(agent, held)[0]["result"], {"stopReason": "cancelled"})

        said, updates = self.answer(agent, self.send(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": "/model"}]))
        self.assertEqual((said["result"]["stopReason"], updates[0]["update"]["content"]["text"]), ("end_turn", "org/other\n"))  # a command answers
        self.assertEqual(self.ask(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": "/nope"}])["error"]["message"], "Unknown command: /nope")
        self.assertIn("No session", self.ask(agent, "session/prompt", sessionId="nobody", prompt=[])["error"]["message"])
        self.assertEqual(json.loads(self.config.read_text()), self.settings)  # what the client set was the session's alone
        agent.stdin.close()
        self.assertEqual((agent.wait(), list((self.home / ".a0lite/sessions").iterdir())), (0, []))  # the workers went with it

        agent = self.client()  # another one goes on with the chat
        self.assertEqual(self.ask(agent, "session/resume", sessionId=one, cwd=str(self.home / "work"), mcpServers=[])["result"]["sessionId"], one)
        done, updates = self.answer(agent, self.send(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": "go"}]))
        self.assertEqual(updates[-1]["update"]["content"]["text"], f"users: {one} in {self.home / 'work'}")
        messages = (self.home / ".a0lite/chats" / one / "messages.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(line)["role"] for line in messages], ["system", *["user", "assistant", "tool", "assistant"] * 2])


if __name__ == "__main__":
    unittest.main()
