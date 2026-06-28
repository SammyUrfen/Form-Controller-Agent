"""Phase 3 test: one full LLM round-trip grounded by Set-of-Marks.

Builds an annotated screenshot + element list of the target page, asks the model
to identify and click the Bug Title field, parses the returned tool call (native
or fallback), and executes it. Validates that the model picks the right element
and that click_on_screen receives code-grounded coordinates.

Run: python test_phase3_single_call.py
"""

from __future__ import annotations

import base64

from config import SCREENSHOTS_DIR, settings
from browser.controller import BrowserController
from browser.element_detector import build_set_of_marks, format_element_list
from browser import tools
from agent.prompts import SYSTEM_PROMPT, TOOLS
from llm.client import LLMClient


def image_data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


def main() -> None:
    settings.validate()
    controller = BrowserController(headless=settings.headless)
    page = controller.open_browser()
    llm = LLMClient()
    try:
        controller.navigate_to_url(settings.target_url)
        page.locator("textarea[name='description']").scroll_into_view_if_needed()
        page.wait_for_timeout(500)

        annotated, elements = build_set_of_marks(
            page, save_path=SCREENSHOTS_DIR / "phase3_observation.png"
        )
        element_text = format_element_list(elements)

        task = (
            "Click the 'Bug Title' text field so it becomes focused. "
            "Use the element list to find its exact coordinates."
        )
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": f"TASK: {task}\n\nElements in view:\n{element_text}"},
                    {"type": "image_url", "image_url": {"url": image_data_url(annotated)}},
                ],
            },
        ]

        print("Sending observation to model...\n")
        resp = llm.decide(messages, TOOLS)

        print("--- raw content (thought + text) ---")
        print((resp.content or "")[:400])
        print("\n--- parsed tool call ---")
        print("source       :", resp.tool_call.source if resp.tool_call else None)
        print("tool_call    :", resp.tool_call)
        print("finish_reason:", resp.finish_reason)

        if not resp.tool_call:
            print("\nPHASE 3 FAIL ❌  (no tool call parsed)")
            return

        tc = resp.tool_call
        # The model should choose click_on_screen at the Bug Title coordinates.
        title = next((e for e in elements if e.name == "title"), None)
        ok_name = tc.name == "click_on_screen"
        near = False
        if ok_name and title and "x" in tc.arguments and "y" in tc.arguments:
            near = abs(tc.arguments["x"] - title.x) < 80 and abs(tc.arguments["y"] - title.y) < 60

        if ok_name and "x" in tc.arguments:
            print("\nExecuting:", tc.name, tc.arguments)
            print("  ", tools.click_on_screen(page, tc.arguments["x"], tc.arguments["y"]))
            # Confirm focus landed on the title input.
            focused = page.evaluate("() => (document.activeElement||{}).name || ''")
            print("   focused element name:", repr(focused))
            near = near and focused == "title"

        print("\nPHASE 3", "PASS ✅" if (ok_name and near) else "PARTIAL/REVIEW ⚠️")
    finally:
        controller.close()


if __name__ == "__main__":
    main()
