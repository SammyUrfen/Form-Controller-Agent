"""The seven browser primitives required by the assignment.

Each tool is a small, self-contained function that wraps a Playwright ``Page``.
They are deliberately thin: one responsibility each, a typed exception on
failure, and no knowledge of the LLM or the agent loop. This is the layer the
agent composes to act on the page.

Required primitives:
    open_browser       (see controller.BrowserController.open_browser)
    navigate_to_url    (see controller.BrowserController.navigate_to_url)
    take_screenshot
    click_on_screen
    send_keys
    scroll
    double_click

``open_browser`` and ``navigate_to_url`` live in ``controller.py`` because they
manage the Playwright lifecycle (the browser/context objects that must be kept
alive and closed). The five stateless, page-acting primitives live here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .exceptions import InteractionError, ScreenshotError


def take_screenshot(page: Page, save_path: Optional[str | Path] = None) -> bytes:
    """Capture the current viewport as PNG bytes.

    Captures the *viewport* (not the full page) so that the pixel coordinates
    seen in the image line up 1:1 with the coordinates accepted by
    ``click_on_screen`` / ``double_click``. Optionally also writes the PNG to
    ``save_path`` for debugging and demos.
    """
    try:
        png = page.screenshot(full_page=False)
    except PlaywrightError as e:
        raise ScreenshotError(f"Failed to take screenshot: {e}") from e

    if save_path is not None:
        path = Path(save_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
    return png


def click_on_screen(page: Page, x: int, y: int) -> str:
    """Single left-click at viewport pixel ``(x, y)``.

    Coordinates are CSS pixels relative to the top-left of the viewport, which
    is exactly what the Set-of-Marks grounding layer produces from real DOM
    bounding boxes.
    """
    try:
        page.mouse.click(x, y)
        return f"Clicked at ({x}, {y})."
    except PlaywrightError as e:
        raise InteractionError(f"Failed to click at ({x}, {y}): {e}") from e


def double_click(page: Page, x: int, y: int) -> str:
    """Double-click at viewport pixel ``(x, y)``.

    Useful for selecting a word or activating controls that need a double-click.
    """
    try:
        page.mouse.dblclick(x, y)
        return f"Double-clicked at ({x}, {y})."
    except PlaywrightError as e:
        raise InteractionError(f"Failed to double-click at ({x}, {y}): {e}") from e


def send_keys(page: Page, text: str) -> str:
    """Type ``text`` into whatever element currently holds focus.

    A small per-character delay makes typing reliable in React-controlled
    inputs (which can drop characters typed faster than their state updates).
    Focus is normally established first with ``click_on_screen`` on the field.
    """
    try:
        page.keyboard.type(text, delay=20)
        preview = text if len(text) <= 60 else text[:57] + "..."
        return f"Typed {len(text)} characters: {preview!r}"
    except PlaywrightError as e:
        raise InteractionError(f"Failed to type text: {e}") from e


def scroll(page: Page, dx: int, dy: int) -> str:
    """Scroll the page by ``(dx, dy)`` pixels using the mouse wheel.

    Positive ``dy`` scrolls down, negative scrolls up. Used to bring
    off-screen form elements into the viewport before interacting with them.

    The result string reports the new scroll position and—crucially—whether the
    bottom of the page has been reached. This gives the agent a reliable stop
    signal when its task is to fill every field down the whole page (instead of
    guessing from the screenshot and finishing too early).
    """
    try:
        page.mouse.wheel(dx, dy)
        # Give the page a beat to settle / lazy-render after scrolling.
        page.wait_for_timeout(300)
        pos = page.evaluate(
            """() => {
                const se = document.scrollingElement || document.documentElement;
                return {
                    y: Math.round(se.scrollTop),
                    h: Math.round(se.scrollHeight),
                    vh: Math.round(window.innerHeight),
                };
            }"""
        )
        y, h, vh = int(pos["y"]), int(pos["h"]), int(pos["vh"])
        scrollable = max(0, h - vh)
        remaining = max(0, h - (y + vh))
        at_bottom = remaining <= 2
        pct = round(100 * (y + vh) / h) if h else 100
        if at_bottom:
            return (
                f"Scrolled by ({dx}, {dy}). Reached the BOTTOM of the page "
                f"(~{pct}% of the page has been seen; nothing more below). "
                f"If every text field is now filled, the task is complete."
            )
        return (
            f"Scrolled by ({dx}, {dy}). NOT at the bottom yet: viewport top is at "
            f"{y}px of {scrollable}px scrollable (~{pct}% down); about {remaining}px "
            f"of content remain below. Fill any empty fields now in view, then keep scrolling."
        )
    except PlaywrightError as e:
        raise InteractionError(f"Failed to scroll by ({dx}, {dy}): {e}") from e


def press_key(page: Page, key: str) -> str:
    """Press a single named key (e.g. ``Tab``, ``Enter``, ``Backspace``).

    A small helper used by the agent to move focus or submit; not one of the
    seven required primitives but built on the same keyboard interface.
    """
    try:
        page.keyboard.press(key)
        return f"Pressed key: {key}"
    except PlaywrightError as e:
        raise InteractionError(f"Failed to press key {key!r}: {e}") from e
