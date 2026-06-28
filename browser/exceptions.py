"""Typed exceptions for the browser layer.

Every browser tool raises one of these on failure instead of letting a raw
Playwright error escape. The agent loop catches ``BrowserToolError`` and feeds
a readable message back to the LLM, so a single failed action never crashes the
whole run.
"""

from __future__ import annotations


class BrowserToolError(Exception):
    """Base class for any recoverable browser-tool failure."""


class BrowserNotStartedError(BrowserToolError):
    """A tool was called before ``open_browser`` created a page."""


class NavigationTimeoutError(BrowserToolError):
    """``navigate_to_url`` could not load the page within the timeout."""


class ElementNotFoundError(BrowserToolError):
    """A targeted element could not be located on the page."""


class ScreenshotError(BrowserToolError):
    """The browser failed to produce a screenshot."""


class InteractionError(BrowserToolError):
    """A click / type / scroll interaction failed to execute."""
