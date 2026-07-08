import json
import unittest

from ollama_client import (
    OllamaResponseError,
    build_chat_payload,
    parse_chat_content,
    request_chat_content,
)


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self.body.encode("utf-8")


class OllamaClientTests(unittest.TestCase):
    def test_builds_chat_payload(self):
        schema = {"type": "object"}

        payload = build_chat_payload(
            model="qwen3:8b",
            system_prompt="system",
            user_prompt="user",
            temperature=0,
            num_ctx=32768,
            schema=schema,
        )

        self.assertEqual(payload["model"], "qwen3:8b")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertEqual(payload["messages"][1]["content"], "user")
        self.assertFalse(payload["stream"])
        self.assertFalse(payload["think"])
        self.assertEqual(payload["format"], schema)
        self.assertEqual(payload["options"]["num_ctx"], 32768)

    def test_parses_chat_content(self):
        raw = json.dumps({"message": {"content": "{\"items\": []}"}})

        self.assertEqual(parse_chat_content(raw), "{\"items\": []}")

    def test_rejects_invalid_chat_shape(self):
        with self.assertRaises(OllamaResponseError):
            parse_chat_content(json.dumps({"message": {}}))

    def test_request_chat_content_uses_http_post(self):
        calls = []

        def fake_urlopen(request, timeout):
            calls.append((request, timeout))
            return FakeResponse(json.dumps({"message": {"content": "ok"}}))

        content = request_chat_content(
            model="fake",
            system_prompt="system",
            user_prompt="user",
            temperature=0,
            num_ctx=4096,
            schema={"type": "object"},
            url="http://localhost:11434/api/chat",
            timeout=123,
            urlopen=fake_urlopen,
        )

        self.assertEqual(content, "ok")
        self.assertEqual(calls[0][0].get_method(), "POST")
        self.assertEqual(calls[0][1], 123)


if __name__ == "__main__":
    unittest.main()
