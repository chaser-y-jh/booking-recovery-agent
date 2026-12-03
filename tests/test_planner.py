import io
import json
import unittest
from unittest.mock import patch

from booking_agent.planner import ollama_planner


class LocalModelContractTests(unittest.TestCase):
    def test_preference_and_candidates_reach_the_adapter(self):
        def serve(request, timeout):
            payload = json.loads(request.data)
            self.assertEqual(request.full_url, "http://localhost:11434/api/chat")
            self.assertEqual(payload["format"]["properties"]["room"]["enum"], ["A", "B"])
            user_input = json.loads(payload["messages"][-1]["content"])
            self.assertEqual(user_input["preference"], "留两个空位")
            self.assertEqual(user_input["attendees"], 6)
            return io.BytesIO(json.dumps({"message": {"content": '{"room":"B"}'}}).encode())

        with patch("booking_agent.planner.urlopen", side_effect=serve):
            self.assertEqual(ollama_planner("demo", "留两个空位", 6)(["A", "B"]), "B")

    def test_bad_model_reply_is_rejected(self):
        for content in ("sorry", '{"room":"C"}'):
            with self.subTest(content=content):
                reply = io.BytesIO(json.dumps({"message": {"content": content}}).encode())
                with patch("booking_agent.planner.urlopen", return_value=reply), self.assertRaises(ValueError):
                    ollama_planner("demo", "", 6)(["A"])
