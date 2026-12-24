from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.response import addinfourl

from core import consent
from core.llm import Client, MAX_RESPONSE_BYTES, ModelError
from core.memory import Memory
from core.prompt import build_chat_messages
from core.store import _open_database


def answer(content):
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


def response(body=answer("- signal"), status=200):
    stream = BytesIO(body)
    stream.status = status
    return stream


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.transport = Mock(side_effect=lambda req, timeout: response())
        self.notices = []
        self.client = Client(api_key="private-key", timeout=17,
                             transport=self.transport, notify=self.notices.append)

    def test_summary_request_and_announcement(self):
        self.assertEqual(self.notices, [])
        self.transport.side_effect = lambda req, timeout: (
            response() if self.notices else self.fail("Missing destination notice")
        )
        self.assertEqual(self.client.summary("source"), "- signal")
        self.client.summary("next")
        self.assertEqual(len(self.notices), 1)
        self.assertIn("127.0.0.1", self.notices[0])
        self.assertIn("qwen3:4b-instruct", self.notices[0])
        self.assertNotIn("private-key", self.notices[0])
        call = self.transport.call_args_list[0]
        self.assertEqual(call.kwargs["timeout"], 17)
        req = call.args[0]
        self.assertEqual(req.full_url, "http://127.0.0.1:11434/v1/chat/completions")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("Authorization"), "Bearer private-key")
        self.assertEqual(req.get_header("Content-type"), "application/json")
        payload = json.loads(req.data)
        self.assertEqual(payload["model"], "qwen3:4b-instruct")
        self.assertIs(payload["stream"], False)
        self.assertLessEqual(payload["temperature"], 0.2)
        instruction, source = payload["messages"]
        self.assertEqual(source, {"role": "user", "content": "source"})
        self.assertEqual(instruction["role"], "system")
        for phrase in ("only a bullet list of facts", "names", "quantities", "passwords",
                       "codes", "signals", "promises", "places", "times",
                       "only the corrected value", "say it was corrected",
                       "no prose", "no story", "no invented facts"):
            self.assertIn(phrase, instruction["content"].lower())

    def test_destinations_and_optional_key(self):
        for url in ("http://localhost", "http://[::1]:11434",
                    "https://models.invalid"):
            with self.subTest(url=url):
                Client(url + "/v1/", model="custom", allow_remote=url.startswith("https"),
                       transport=self.transport, notify=self.notices.append).summary("test")
                req = self.transport.call_args.args[0]
                self.assertEqual(req.full_url, url + "/v1/chat/completions")
                self.assertFalse(req.has_header("Authorization"))
                self.assertEqual(json.loads(req.data)["model"], "custom")
        self.transport.reset_mock()
        for url, remote in (("https://models.invalid", False),
                            ("http://localhost.invalid", False),
                            ("http://evil-localhost", False),
                            ("http://evil.localhost", False),
                            ("http://127.0.0.1.invalid", False),
                            ("http://models.invalid", True),
                            ("http://localhost@models.invalid", False)):
            with self.subTest(url=url), self.assertRaises(ValueError):
                Client(url, allow_remote=remote, transport=self.transport).summary("test")
        self.transport.assert_not_called()

    @patch("urllib.request.getproxies", return_value={"http": "http://proxy.invalid"})
    @patch("urllib.request.HTTPHandler.http_open")
    def test_no_proxies_or_redirects(self, http_open, proxies):
        headers = Message()
        headers["Location"] = "http://localhost/other"
        redirect = addinfourl(BytesIO(), headers, "http://localhost/v1", 302)
        redirect.msg = "Found"
        http_open.side_effect = [redirect, AssertionError("Unexpected second request")]
        client = Client("http://localhost/v1", notify=self.notices.append)
        with self.assertRaises(ModelError):
            client.summary("test")
        http_open.assert_called_once()
        proxies.assert_not_called()

    def test_failures_disclose_no_sensitive_data(self):
        secret = "private-key private-prompt private-response"
        for label, result in (
            ("status", response(answer(secret), 500)),
            ("json", response(secret.encode())),
            ("missing", response(b'{"choices":[{"message":{}}]}')),
            ("empty", response(answer(""))),
            ("blank", response(answer("  "))),
            ("wrong type", response(answer(42))),
            ("oversize", response(answer(secret) + b" " * MAX_RESPONSE_BYTES)),
            ("transport", OSError(secret)),
        ):
            with self.subTest(label=label):
                self.transport.side_effect = [result]
                with self.assertRaises(ModelError) as caught:
                    self.client.summary("private-prompt")
                for token in secret.split():
                    self.assertNotIn(token, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)

    def test_chat_facts_history_and_consent(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        db = _open_database(Path(home) / "data.sqlite")
        self.addCleanup(db.close)
        memory = Memory(db, model=self.client.summary)
        raw = memory.record_turn("story", "companion", "fiction", "private-pier")
        text = "indigo-ferry\n  Wait until dawn. "
        story = memory.write_summary("companion", "fiction", text, [raw])
        memory.write_summary("companion", "fiction", "unshared-code", [raw])
        memory.write_user_note("story", "companion", "real", "private-note")
        grant = consent.request(memory, story, "reflection", lambda _: True)
        memory.write_user_note("trip", "reflection", "real", "Speak slowly.")
        turn = memory.record_turn("trip", "reflection", "real", "Earlier question")
        memory.append_reply(turn, "assistant", "Earlier reply")
        memory.summarize("reflection", "real", [turn])
        self.client.chat(memory, "reflection", "What time?")
        messages = json.loads(self.transport.call_args.args[0].data)["messages"]
        self.assertEqual([m["role"] for m in messages],
                         ["system", "system", "user", "assistant", "user"])
        self.assertEqual([m["content"] for m in messages[2:]],
                         ["Earlier question", "Earlier reply", "What time?"])
        facts = messages[1]["content"]
        self.assertTrue(facts.startswith("Known facts\n"))
        self.assertIn("answer from these facts", facts.lower())
        self.assertEqual(facts.split("\n\n")[1:], [
            "Speak slowly.", "- signal", "[FICTION - not a real experience] " + text])
        for private in ("private-pier", "unshared-code", "private-note"):
            self.assertNotIn(private, str(messages))
        local = build_chat_messages(memory, "companion", "Continue")
        self.assertIn("[FICTION - not a real experience] " + text, local[1]["content"])
        self.assertNotIn("Speak slowly.", str(local))
        consent.revoke(memory, grant)
        self.assertNotIn("indigo-ferry", str(build_chat_messages(memory, "reflection", "?")))
