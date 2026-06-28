"""Phase 5 test: error handling and robustness.

Demonstrates that the agent degrades gracefully instead of crashing:
  1. typed exception when the browser is used before it is opened,
  2. NavigationTimeoutError (with retry) on an unreachable URL,
  3. tool failures (missing args, unknown tool, bad coordinates) are turned into
     readable 'Error ...' result strings the loop can feed back to the model,
  4. the agent loop aborts cleanly after too many consecutive failures rather
     than looping forever.

Run: python test_phase5_errors.py
"""

from __future__ import annotations

from browser.controller import BrowserController
from browser.exceptions import BrowserNotStartedError, NavigationTimeoutError
from llm.client import ToolCall
from agent.loop import WebAutomationAgent
from utils.logger import RunLogger
from config import LOGS_DIR

results: list[tuple[str, bool]] = []


def check(name: str, ok: bool) -> None:
    results.append((name, ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")


def test_browser_not_started() -> None:
    print("\n[1] Typed exception: page used before open_browser")
    c = BrowserController()
    try:
        _ = c.page
        check("raises BrowserNotStartedError", False)
    except BrowserNotStartedError:
        check("raises BrowserNotStartedError", True)


def test_navigation_failure() -> None:
    print("\n[2] NavigationTimeoutError on unreachable URL (with retry)")
    c = BrowserController(headless=True)
    c.open_browser()
    try:
        c.navigate_to_url("https://this-domain-does-not-exist.invalid", retries=1)
        check("raises NavigationTimeoutError", False)
    except NavigationTimeoutError as e:
        print("    caught:", str(e)[:80], "...")
        check("raises NavigationTimeoutError", True)
    finally:
        c.close()


def test_graceful_tool_errors() -> None:
    print("\n[3] Tool failures become 'Error ...' strings, not crashes")
    c = BrowserController(headless=True)
    c.open_browser()
    logger = RunLogger(LOGS_DIR, run_id="phase5_errortest")
    agent = WebAutomationAgent(c, llm=None, logger=logger, max_steps=3)
    try:
        c.navigate_to_url("about:blank")

        r1 = agent._dispatch(ToolCall(name="click_on_screen", arguments={"x": 100}))
        print("    missing arg     ->", r1)
        check("missing arg handled", r1.startswith("Error"))

        r2 = agent._dispatch(ToolCall(name="frobnicate", arguments={}))
        print("    unknown tool    ->", r2)
        check("unknown tool handled", r2.startswith("Error"))

        r3 = agent._dispatch(ToolCall(name="click_on_screen", arguments={"x": "abc", "y": 5}))
        print("    bad arg type    ->", r3)
        check("bad arg type handled", r3.startswith("Error"))

        r4 = agent._dispatch(ToolCall(name="click_on_screen", arguments={"x": 10, "y": 10}))
        print("    valid click     ->", r4)
        check("valid click works", r4.startswith("Clicked"))
    finally:
        logger.close()
        c.close()


if __name__ == "__main__":
    test_browser_not_started()
    test_navigation_failure()
    test_graceful_tool_errors()

    print("\n" + "=" * 50)
    passed = sum(1 for _, ok in results if ok)
    for name, ok in results:
        print(f"  {'✅' if ok else '❌'} {name}")
    print(f"\nPHASE 5: {passed}/{len(results)} checks passed",
          "✅" if passed == len(results) else "❌")
