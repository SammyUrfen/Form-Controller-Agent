"""The ReAct-style orchestration loop.

observe (Set-of-Marks screenshot + element list)
  -> think (LLM picks one tool call)
    -> act (execute the browser tool)
      -> observe again ...

repeating until the model calls ``task_complete``, a step limit is hit, or too
many consecutive failures occur. Every tool failure is caught and fed back to
the model as a result string instead of crashing the run.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from browser import tools
from browser.controller import BrowserController
from browser.element_detector import Element, build_set_of_marks, format_element_list
from browser.exceptions import BrowserToolError
from llm.client import LLMClient, ToolCall, strip_thought
from utils.logger import RunLogger

from .memory import ConversationMemory
from .prompts import SYSTEM_PROMPT, TOOLS


@dataclass
class AgentResult:
    success: bool
    steps_taken: int
    reason: str
    summary: str = ""


def _image_data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


class WebAutomationAgent:
    """Drives a browser to complete a natural-language web task autonomously."""

    def __init__(
        self,
        controller: BrowserController,
        llm: LLMClient,
        logger: RunLogger,
        max_steps: int = 12,
        screenshots_dir: Optional[Path] = None,
        max_consecutive_failures: int = 4,
    ) -> None:
        self.controller = controller
        self.llm = llm
        self.logger = logger
        self.max_steps = max_steps
        self.screenshots_dir = screenshots_dir
        self.max_consecutive_failures = max_consecutive_failures

    # -- observation ---------------------------------------------------------
    def _observe(self, step: int) -> tuple[str, str, list[Element]]:
        """Capture a Set-of-Marks observation; return (data_url, text, elements)."""
        page = self.controller.page
        save_path = (
            self.screenshots_dir / f"step_{step:02d}.png"
            if self.screenshots_dir
            else None
        )
        annotated, elements = build_set_of_marks(page, save_path=save_path)
        return _image_data_url(annotated), format_element_list(elements), elements

    # -- action dispatch -----------------------------------------------------
    def _dispatch(self, tc: ToolCall) -> str:
        """Execute one parsed tool call, returning a human-readable result."""
        page = self.controller.page
        name, args = tc.name, tc.arguments
        try:
            if name == "click_on_screen":
                return tools.click_on_screen(page, int(args["x"]), int(args["y"]))
            if name == "double_click":
                return tools.double_click(page, int(args["x"]), int(args["y"]))
            if name == "send_keys":
                return tools.send_keys(page, str(args["text"]))
            if name == "scroll":
                return tools.scroll(page, int(args.get("dx", 0)), int(args.get("dy", 0)))
            if name == "take_screenshot":
                tools.take_screenshot(page)
                return "Screenshot captured (a fresh annotated view follows)."
            return f"Error: unknown tool {name!r}."
        except KeyError as e:
            return f"Error: tool {name!r} missing required argument {e}."
        except (ValueError, TypeError) as e:
            return f"Error: bad argument for {name!r}: {e}."
        except BrowserToolError as e:
            return f"Error executing {name!r}: {e}"

    @staticmethod
    def _format_action(tc: ToolCall) -> str:
        arg_str = ", ".join(f"{k}={v!r}" for k, v in tc.arguments.items())
        return f"{tc.name}({arg_str})"

    # -- main loop -----------------------------------------------------------
    def run(self, task: str, url: str) -> AgentResult:
        self.logger.info(f"Task: {task}")
        self.logger.event("run_start", task=task, url=url, max_steps=self.max_steps)

        self.logger.info(f"Navigating to {url}")
        nav = self.controller.navigate_to_url(url)
        self.logger.event("navigate", result=nav)

        memory = ConversationMemory(SYSTEM_PROMPT, task)
        consecutive_failures = 0

        for step in range(1, self.max_steps + 1):
            self.logger.info(f"--- Step {step}/{self.max_steps} ---")

            image_url, element_text, _elements = self._observe(step)
            messages = memory.build_messages(element_text, image_url)

            try:
                resp = self.llm.decide(messages, TOOLS)
            except RuntimeError as e:
                self.logger.error(f"LLM call failed: {e}")
                self.logger.event("llm_error", step=step, error=str(e))
                return AgentResult(False, step, f"LLM error: {e}")

            thought = strip_thought(resp.content)
            tc = resp.tool_call

            # No parseable tool call: tell the model and try again.
            if tc is None:
                consecutive_failures += 1
                result = (
                    "No tool call detected in your reply. Respond by calling "
                    "exactly one tool (e.g. click_on_screen)."
                )
                self.logger.warning(f"No tool call parsed ({resp.parse_error}).")
                self.logger.log_step(step, thought, None, None, result,
                                     source=None, raw_response=resp.content)
                memory.record(thought, "(no tool call)", result)
                if consecutive_failures >= self.max_consecutive_failures:
                    return AgentResult(False, step, "Too many steps with no tool call.")
                continue

            action = self._format_action(tc)
            self.logger.info(f"Decided: {action}  [{tc.source}]")

            # Terminal control tool.
            if tc.name == "task_complete":
                summary = str(tc.arguments.get("summary", "")).strip()
                self.logger.log_step(step, thought, tc.name, tc.arguments,
                                     f"Task complete: {summary}", source=tc.source,
                                     raw_response=resp.content)
                self.logger.event("run_end", success=True, steps=step, summary=summary)
                self.logger.info(f"Task complete: {summary}")
                return AgentResult(True, step, "Model signalled completion.", summary)

            # Browser action.
            result = self._dispatch(tc)
            self.logger.info(f"Result: {result}")
            self.logger.log_step(step, thought, tc.name, tc.arguments, result,
                                 source=tc.source, raw_response=resp.content)
            memory.record(thought, action, result)

            if result.startswith("Error"):
                consecutive_failures += 1
                if consecutive_failures >= self.max_consecutive_failures:
                    self.logger.event("run_end", success=False, steps=step,
                                      reason="too many consecutive failures")
                    return AgentResult(False, step, "Too many consecutive tool failures.")
            else:
                consecutive_failures = 0

        self.logger.event("run_end", success=False, steps=self.max_steps,
                          reason="step limit reached")
        self.logger.warning("Reached step limit without task_complete.")
        return AgentResult(False, self.max_steps, "Reached step limit.")
