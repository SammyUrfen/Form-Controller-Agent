"""Entry point: run the Website Automation Agent on the target task.

Usage:
    python main.py                      # run the default form-fill task
    python main.py --headless           # run without a visible browser window
    python main.py --task "your task"   # override the natural-language task
    python main.py --url  "https://..." # override the target URL

The agent navigates to the page, identifies the Name (Bug Title) and Description
fields on its own via Set-of-Marks grounding, fills them, and reports success.
"""

from __future__ import annotations

import argparse

from config import SCREENSHOTS_DIR, LOGS_DIR, settings
from agent.loop import WebAutomationAgent
from browser.controller import BrowserController
from llm.client import LLMClient
from utils.logger import RunLogger

# The natural-language task. Deliberately describes the goal, not coordinates —
# the agent finds the fields itself.
DEFAULT_TASK = (
    "This page contains a 'Bug Report' form with a 'Bug Title' field (the name "
    "field) and a 'Description' field. Fill in the Bug Title with a concise bug "
    "title, and fill in the Description with a one or two sentence description "
    "of the bug. Once both fields contain text, call task_complete."
)

# Exhaustive "fill the whole page" task used by the --fill-all convenience flag.
# It leans on the agent's per-field EMPTY markers and the scroll tool's
# bottom-of-page signal so the run does not stop after the first viewport.
FILL_ALL_TASK = (
    "Fill in EVERY text input and textarea on this page with short, realistic "
    "sample text suited to each field's label. Work top to bottom: fill all "
    "fields currently marked EMPTY, then scroll down one viewport (scroll dy=700) "
    "to reveal the next fields and fill those too. Keep scrolling and filling, "
    "reading each scroll result, until a scroll result explicitly says you have "
    "reached the BOTTOM of the page and no EMPTY text fields remain in view. Even "
    "if all visible fields are filled, scroll again to check for more whenever the "
    "last scroll said you are NOT at the bottom. Only then call task_complete with "
    "how many fields you filled."
)


def verify_form_filled(page) -> dict:
    """Read the target fields directly to objectively confirm the result."""
    return page.evaluate(
        """() => ({
            title: (document.querySelector("input[name='title']")||{}).value || "",
            description: (document.querySelector("textarea[name='description']")||{}).value || ""
        })"""
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Website Automation Agent")
    parser.add_argument("--task", default=None, help="Natural-language task")
    parser.add_argument(
        "--fill-all",
        action="store_true",
        help="Exhaustively fill every text field down the whole page "
        "(uses a built-in task and a larger step budget).",
    )
    parser.add_argument("--url", default=settings.target_url, help="Target URL")
    parser.add_argument("--headless", action="store_true", help="Run headless")
    parser.add_argument(
        "--max-steps",
        type=int,
        default=None,
        help="Override the step budget (default: 12, or 60 with --fill-all).",
    )
    args = parser.parse_args()

    settings.validate()
    headless = args.headless or settings.headless

    # Resolve the task: explicit --task wins; otherwise --fill-all picks the
    # exhaustive task, else the default bug-report task.
    if args.task is not None:
        task = args.task
    elif args.fill_all:
        task = FILL_ALL_TASK
    else:
        task = DEFAULT_TASK

    # Resolve the step budget: explicit --max-steps wins; --fill-all needs room.
    if args.max_steps is not None:
        max_steps = args.max_steps
    elif args.fill_all:
        max_steps = 60
    else:
        max_steps = settings.max_steps

    logger = RunLogger(LOGS_DIR)
    logger.info(f"Run log: {logger.path}")
    logger.info(f"Model: {settings.model}  |  headless={headless}")

    controller = BrowserController(headless=headless)
    controller.open_browser()
    llm = LLMClient()
    agent = WebAutomationAgent(
        controller=controller,
        llm=llm,
        logger=logger,
        max_steps=max_steps,
        screenshots_dir=SCREENSHOTS_DIR,
    )

    exit_code = 1
    try:
        result = agent.run(task, args.url)

        # Objective check, independent of the model's own claim.
        values = verify_form_filled(controller.page)
        filled = bool(values["title"].strip()) and bool(values["description"].strip())
        logger.event("verification", filled=filled, values=values)

        print("\n" + "=" * 60)
        print("RUN SUMMARY")
        print("=" * 60)
        print(f"Model said complete : {result.success}  ({result.reason})")
        print(f"Steps taken         : {result.steps_taken}")
        print(f"Bug Title  value    : {values['title']!r}")
        print(f"Description value   : {values['description']!r}")
        print(f"Fields filled (verified): {filled}")
        print(f"Log file            : {logger.path}")
        print("=" * 60)

        exit_code = 0 if filled else 1
    finally:
        controller.close()
        logger.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
