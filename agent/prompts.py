"""System prompt and the OpenAI-format tool schemas.

Each of the seven required browser primitives is declared here once as a JSON
schema. The loop dispatches a returned tool call to the matching Python
function in ``browser/tools.py`` purely by name — it never special-cases a tool.
A single control tool, ``task_complete``, lets the model end the run.
"""

from __future__ import annotations

# --- Tool schemas (OpenAI function-calling format) -------------------------

TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "click_on_screen",
            "description": (
                "Single left-click at a pixel coordinate to focus an input or "
                "press a button. Use the exact center=(x,y) shown for the target "
                "element in the element list."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "X pixel coordinate (viewport)"},
                    "y": {"type": "integer", "description": "Y pixel coordinate (viewport)"},
                },
                "required": ["x", "y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_keys",
            "description": (
                "Type text into the element that currently has focus. Always "
                "click_on_screen the target field first to focus it, then call "
                "send_keys with the text to enter."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The text to type"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll",
            "description": (
                "Scroll the page by a pixel delta. Positive dy scrolls down, "
                "negative dy scrolls up. Use to bring off-screen form fields "
                "into view before clicking them."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "dx": {"type": "integer", "description": "Horizontal scroll (usually 0)"},
                    "dy": {"type": "integer", "description": "Vertical scroll in pixels"},
                },
                "required": ["dx", "dy"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "double_click",
            "description": (
                "Double-click at a pixel coordinate (e.g. to select a word in a "
                "field). Use the center=(x,y) of the target element."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "X pixel coordinate (viewport)"},
                    "y": {"type": "integer", "description": "Y pixel coordinate (viewport)"},
                },
                "required": ["x", "y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "take_screenshot",
            "description": (
                "Capture the current page state again. The loop already gives "
                "you a fresh annotated screenshot each step, so only call this "
                "if you explicitly need to re-observe after an action."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "task_complete",
            "description": (
                "Call this when the form has been successfully filled and the "
                "task is done. Provide a short summary of what was filled."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Short summary of the completed task",
                    },
                },
                "required": ["summary"],
            },
        },
    },
]

# Names that map to real functions in browser/tools.py (everything except the
# control tool). Used by the loop to validate / dispatch.
BROWSER_TOOL_NAMES = {
    "click_on_screen",
    "send_keys",
    "scroll",
    "double_click",
    "take_screenshot",
}


SYSTEM_PROMPT = """\
You are a website automation agent that controls a real Chromium browser to \
complete form-filling tasks autonomously.

HOW YOU SEE THE PAGE
Each step you receive a screenshot of the current browser viewport. Every \
interactive element is outlined with a colored, numbered box (Set-of-Marks). \
Below the image you get a one-line summary plus a text list of those same \
elements, for example:

  (3 text field(s) in view, 2 still EMPTY)
  [38] input name='title' label='Bug Title' EMPTY center=(640,726)
  [39] textarea name='description' label='Description' value='Login fails' center=(640,852)
  [40] input name='email' label='Email' EMPTY center=(640,980)

For each text field the list shows its current value, or EMPTY if it has none. \
The summary line tells you how many text fields are in view and how many are \
still EMPTY. The center=(x,y) values are exact pixel coordinates computed from \
the page's real layout. ALWAYS click using these provided coordinates — never \
guess pixel positions from the image yourself.

HOW YOU ACT
You act by calling ONE tool per step. Available tools: click_on_screen, \
send_keys, scroll, double_click, take_screenshot, task_complete.

To fill a text field:
  1. click_on_screen at that field's center=(x,y) to focus it.
  2. send_keys with the text to type into it.

scroll moves the page; positive dy scrolls down. Its result tells you your \
position AND whether you have reached the BOTTOM of the page — read it before \
deciding you are done.

FILLING EVERY FIELD ON A LONG PAGE
When the task is to fill all / every field, be exhaustive and work top to bottom:
  1. Fill every field marked EMPTY in the current viewport (click it, then \
send_keys text appropriate to its label).
  2. When no EMPTY text fields remain in view, call scroll with dy=700 to reveal \
the next section.
  3. Read the scroll result. If it says NOT at the bottom, repeat from step 1 on \
the newly revealed fields.
  4. Only when the scroll result says you have Reached the BOTTOM of the page AND \
no EMPTY text fields remain in view may you call task_complete.
Do NOT call task_complete just because the fields currently on screen are filled \
— on a long page there are almost always more fields below. Even if every visible \
field is already filled, if your most recent scroll said NOT at the bottom, you \
MUST scroll again to check for more fields before finishing. Keep scrolling and \
filling until a scroll result explicitly says you have reached the BOTTOM.

RULES
- Call exactly one tool per step. Do not describe actions in prose instead of \
calling a tool.
- Match elements by their label/name in the list; use that element's \
center=(x,y) for clicks.
- Skip fields that already show a value; only fill the ones marked EMPTY.
- For a short task (e.g. fill two named fields), call task_complete as soon as \
those fields show values. For an "all fields" task, follow the FILLING EVERY \
FIELD protocol above and finish only at the bottom of the page.
- Stay focused on the requested task; do not click navigation links or \
unrelated buttons.
- When you finish, call task_complete with a short summary (e.g. how many fields \
you filled).
"""
