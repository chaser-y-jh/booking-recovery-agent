"""Optional room selection using a local Ollama chat model."""

import json
from collections.abc import Callable
from urllib.error import URLError
from urllib.request import Request, urlopen


def ollama_planner(model: str, preference: str, seats: int) -> Callable[[list[str]], str]:
    def choose(rooms: list[str]) -> str:
        schema = {
            "type": "object",
            "properties": {"room": {"type": "string", "enum": rooms}},
            "required": ["room"],
        }
        payload = {
            "model": model,
            "stream": False,
            "format": schema,
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": "Select one available meeting room. A seats 6; B seats 8. Follow the user's preference where possible. Return JSON with the room ID."},
                {"role": "user", "content": json.dumps({"available": rooms, "attendees": seats, "preference": preference}, ensure_ascii=False)},
            ],
        }
        request = Request("http://localhost:11434/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=60) as response:
                content = json.load(response)["message"]["content"]
            room = json.loads(content)["room"]
        except (URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
            raise ValueError("Local model selection failed. Check Ollama and the model name.") from exc
        if room not in rooms:
            raise ValueError("The model selected a room outside the available candidates.")
        return room

    return choose
