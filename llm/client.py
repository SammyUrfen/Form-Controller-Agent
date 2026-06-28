"""OpenAI-compatible LLM client for Gemma on Google AI Studio.

Wraps the ``openai`` SDK pointed at Google's OpenAI-compatible endpoint and
normalises the model's reply into a single ``ToolCall``. Two parsing paths:

  * native  — the model returns a proper ``tool_calls`` array (the happy path,
              which Gemma does support through this endpoint), or
  * fallback — the model puts the call in plain text; we strip its
               ``<thought>...</thought>`` reasoning, then extract a JSON object
               (optionally inside a code fence or Gemma tool-call markers).

The agent loop never has to know which path was taken. Transient API failures
(rate limits, timeouts, 5xx) are retried with exponential backoff so a free-tier
key doesn't kill a live demo.
"""

from __future__ import annotations

import ast
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

from config import settings

# Stripped from text before JSON extraction — Gemma emits a reasoning preamble.
_THOUGHT_RE = re.compile(r"<thought>.*?</thought>", re.DOTALL | re.IGNORECASE)
_TOOLCALL_MARKER_RE = re.compile(
    r"<\|?tool_call\|?>(.*?)<\|?/?tool_call\|?>", re.DOTALL | re.IGNORECASE
)

# Maps positional args to parameter names when the model emits a Python-style
# call like ``click_on_screen(640, 924)`` instead of keyword arguments.
_POSITIONAL_PARAMS = {
    "click_on_screen": ["x", "y"],
    "double_click": ["x", "y"],
    "scroll": ["dx", "dy"],
    "send_keys": ["text"],
    "press_key": ["key"],
    "take_screenshot": [],
    "task_complete": ["summary"],
}


@dataclass
class ToolCall:
    """A single normalised tool call the loop can dispatch."""

    name: str
    arguments: dict
    call_id: Optional[str] = None  # native id, echoed back in the tool result
    source: str = "native"  # "native" | "text-fallback"


@dataclass
class LLMResponse:
    """Everything the loop and logger need from one model turn."""

    tool_call: Optional[ToolCall]
    content: Optional[str]  # raw text content the model returned (with thought)
    raw_message: Any = field(default=None, repr=False)
    finish_reason: Optional[str] = None
    parse_error: Optional[str] = None


def strip_thought(text: str | None) -> str:
    """Remove Gemma's ``<thought>...</thought>`` block, return the remainder."""
    if not text:
        return ""
    return _THOUGHT_RE.sub("", text).strip()


def _extract_json_object(text: str) -> Optional[dict]:
    """Best-effort: pull the first JSON object out of free text."""
    candidates: list[str] = []

    # 1) Gemma-style tool-call markers.
    for m in _TOOLCALL_MARKER_RE.finditer(text):
        candidates.append(m.group(1).strip())

    # 2) ```json ... ``` or ``` ... ``` fenced blocks.
    for m in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL):
        candidates.append(m.group(1))

    # 3) The first balanced {...} anywhere in the text.
    brace = _first_balanced_object(text)
    if brace:
        candidates.append(brace)

    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def _first_balanced_object(text: str) -> Optional[str]:
    """Return the first brace-balanced JSON object substring, or None."""
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return text[start : i + 1]
        start = text.find("{", start + 1)
    return None


def _normalise_tool_dict(obj: dict) -> Optional[ToolCall]:
    """Turn a parsed JSON dict into a ToolCall, tolerating key variants."""
    name = obj.get("name") or obj.get("tool") or obj.get("function")
    if isinstance(name, dict):  # e.g. {"function": {"name": ...}}
        name = name.get("name")
    if not name:
        return None
    args = (
        obj.get("arguments")
        or obj.get("args")
        or obj.get("parameters")
        or obj.get("input")
        or {}
    )
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {}
    if not isinstance(args, dict):
        args = {}
    return ToolCall(name=str(name), arguments=args, source="text-fallback")


def _balanced_parens(text: str, open_idx: int) -> Optional[str]:
    """Return substring from ``open_idx`` ('(') through its matching ')'."""
    depth, in_str, quote, esc = 0, False, "", False
    for i in range(open_idx, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                in_str = False
        else:
            if ch in "\"'":
                in_str, quote = True, ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return text[open_idx : i + 1]
    return None


def _parse_python_call(text: str, known_names: set[str]) -> Optional[ToolCall]:
    """Parse a Python-style call like ``click_on_screen(x=640, y=924)``.

    Gemma sometimes emits the tool call inline as a function call rather than as
    native ``tool_calls`` or JSON. We locate a known tool name followed by '(',
    extract the balanced parentheses, and parse it with ``ast`` (which correctly
    handles quoted strings containing commas).
    """
    for m in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", text):
        name = m.group(1)
        if name not in known_names:
            continue
        paren = _balanced_parens(text, m.end() - 1)
        if not paren:
            continue
        try:
            node = ast.parse(name + paren, mode="eval").body
        except SyntaxError:
            continue
        if not isinstance(node, ast.Call):
            continue
        args: dict = {}
        positional = _POSITIONAL_PARAMS.get(name, [])
        for i, a in enumerate(node.args):  # positional -> named by tool schema
            try:
                value = ast.literal_eval(a)
            except (ValueError, SyntaxError):
                continue
            if i < len(positional):
                args[positional[i]] = value
        for kw in node.keywords:  # explicit keyword args
            if kw.arg is None:
                continue
            try:
                args[kw.arg] = ast.literal_eval(kw.value)
            except (ValueError, SyntaxError):
                continue
        return ToolCall(name=name, arguments=args, source="text-fallback")
    return None


def parse_text_tool_call(text: str, known_names: set[str]) -> Optional[ToolCall]:
    """Best-effort extraction of a tool call from a plain-text reply.

    Tries the Python-call form first (the shape Gemma tends to emit), then falls
    back to a JSON object (``{"name": ..., "arguments": {...}}`` and variants).
    """
    cleaned = strip_thought(text)
    if not cleaned:
        return None
    call = _parse_python_call(cleaned, known_names)
    if call:
        return call
    obj = _extract_json_object(cleaned)
    return _normalise_tool_dict(obj) if obj else None


class LLMClient:
    """Thin wrapper exposing a single ``decide`` call to the agent loop."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        max_retries: int = 4,
    ) -> None:
        self.model = model or settings.model
        self.max_retries = max_retries
        self.client = OpenAI(
            api_key=api_key or settings.api_key,
            base_url=base_url or settings.base_url,
        )

    def _create_with_retry(self, **kwargs):
        """Call chat.completions.create with exponential backoff on transient errors."""
        delay = 2.0
        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                return self.client.chat.completions.create(**kwargs)
            except (RateLimitError, APITimeoutError, APIConnectionError,
                    InternalServerError) as e:
                last_error = e
                if attempt == self.max_retries:
                    break
                time.sleep(delay)
                delay *= 2  # 2s, 4s, 8s, ...
        raise RuntimeError(f"LLM request failed after {self.max_retries} attempts: {last_error}")

    def decide(self, messages: list[dict], tools: list[dict]) -> LLMResponse:
        """Send the conversation + tool schemas and return one normalised reply."""
        resp = self._create_with_retry(
            model=self.model,
            messages=messages,
            tools=tools,
            temperature=0.0,
        )
        msg = resp.choices[0].message
        finish = resp.choices[0].finish_reason

        # --- native path ---
        if getattr(msg, "tool_calls", None):
            tc = msg.tool_calls[0]
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            return LLMResponse(
                tool_call=ToolCall(
                    name=tc.function.name,
                    arguments=args if isinstance(args, dict) else {},
                    call_id=tc.id,
                    source="native",
                ),
                content=msg.content,
                raw_message=msg,
                finish_reason=finish,
            )

        # --- fallback path: parse a tool call out of the text ---
        known_names = {
            t["function"]["name"] for t in tools if "function" in t
        }
        tool_call = parse_text_tool_call(msg.content or "", known_names)
        return LLMResponse(
            tool_call=tool_call,
            content=msg.content,
            raw_message=msg,
            finish_reason=finish,
            parse_error=None if tool_call else "no tool call found in response",
        )
