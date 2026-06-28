"""Phase 0 smoke test: prove the Gemma endpoint works before building the agent.

Exercises three capabilities the agent depends on:
  1. plain text chat completion,
  2. multimodal input (a tiny generated PNG sent inline),
  3. tool / function calling (does it come back as native tool_calls?).

Run: python smoke_test.py
"""

from __future__ import annotations

import base64
import io

from openai import OpenAI
from PIL import Image

from config import settings

settings.validate()
client = OpenAI(api_key=settings.api_key, base_url=settings.base_url)


def test_text() -> None:
    print("\n[1] TEXT COMPLETION")
    resp = client.chat.completions.create(
        model=settings.model,
        messages=[{"role": "user", "content": "Reply with exactly the word: PONG"}],
    )
    print("    response:", repr(resp.choices[0].message.content))


def test_vision() -> None:
    print("\n[2] MULTIMODAL (image input)")
    # Build a small red square PNG in memory.
    img = Image.new("RGB", (64, 64), (220, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    try:
        resp = client.chat.completions.create(
            model=settings.model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "What single color fills this image? One word."},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                    ],
                }
            ],
        )
        print("    response:", repr(resp.choices[0].message.content))
    except Exception as e:  # noqa: BLE001
        print("    VISION ERROR:", type(e).__name__, str(e)[:300])


def test_tools() -> None:
    print("\n[3] TOOL / FUNCTION CALLING")
    tools = [
        {
            "type": "function",
            "function": {
                "name": "click_on_screen",
                "description": "Click at a pixel coordinate.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "x": {"type": "integer"},
                        "y": {"type": "integer"},
                    },
                    "required": ["x", "y"],
                },
            },
        }
    ]
    try:
        resp = client.chat.completions.create(
            model=settings.model,
            messages=[
                {
                    "role": "user",
                    "content": "Click at pixel x=100, y=200 using the click_on_screen tool.",
                }
            ],
            tools=tools,
        )
        msg = resp.choices[0].message
        print("    tool_calls:", msg.tool_calls)
        print("    content   :", repr(msg.content))
    except Exception as e:  # noqa: BLE001
        print("    TOOLS ERROR:", type(e).__name__, str(e)[:300])


if __name__ == "__main__":
    print(f"endpoint = {settings.base_url}")
    print(f"model    = {settings.model}")
    test_text()
    test_vision()
    test_tools()
    print("\nSMOKE TEST DONE")
