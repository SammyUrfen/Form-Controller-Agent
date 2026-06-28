"""Playwright lifecycle management: ``open_browser`` and ``navigate_to_url``.

The other five primitives in ``tools.py`` are stateless functions on a page.
These two are different: they create and own the long-lived Playwright objects
(the playwright driver, the browser, the context) that must be kept referenced
for the duration of a run and torn down cleanly at the end. Wrapping them in a
small controller keeps that lifetime in one place and gives the agent a single
``page`` handle to act on.
"""

from __future__ import annotations

from typing import Optional

from playwright.sync_api import Browser, BrowserContext, Page, Playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from .exceptions import BrowserNotStartedError, NavigationTimeoutError

# A fixed viewport with device_scale_factor=1 guarantees screenshot pixels map
# 1:1 to the CSS pixel coordinates used by click_on_screen / double_click.
# 1024px tall keeps the compact target form (title + description) fully visible
# at load; the scroll tool handles anything off-screen on larger forms.
DEFAULT_VIEWPORT = {"width": 1280, "height": 1024}


class BrowserController:
    """Owns the Playwright browser/context/page and exposes lifecycle tools."""

    def __init__(self, headless: bool = False, viewport: Optional[dict] = None) -> None:
        self.headless = headless
        self.viewport = viewport or DEFAULT_VIEWPORT
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None

    # -- required primitive #2: open_browser ---------------------------------
    def open_browser(self) -> Page:
        """Launch Chromium and return a ready-to-use page.

        Headed by default (good for the live viva demo); pass ``headless=True``
        for CI or headless runs.
        """
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(headless=self.headless)
        self._context = self._browser.new_context(
            viewport=self.viewport,
            device_scale_factor=1,
        )
        # A generous default so slow CI machines don't trip short timeouts.
        self._context.set_default_timeout(30_000)
        self._page = self._context.new_page()
        return self._page

    # -- required primitive #3: navigate_to_url ------------------------------
    def navigate_to_url(self, url: str, retries: int = 2) -> str:
        """Navigate the current page to ``url`` with a timeout and retry.

        Waits for ``domcontentloaded`` rather than full ``load`` so heavy docs
        pages (with lots of lazy assets) don't time out before the form is
        interactive, then settles briefly for client-side rendering.
        """
        page = self.page
        last_error: Optional[Exception] = None
        for attempt in range(1, retries + 1):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                page.wait_for_timeout(1500)  # let React hydrate the form
                return f"Navigated to {url}"
            except (PlaywrightTimeoutError, PlaywrightError) as e:
                last_error = e
        raise NavigationTimeoutError(
            f"Failed to navigate to {url} after {retries} attempts: {last_error}"
        )

    @property
    def page(self) -> Page:
        """Return the live page, or raise if the browser was never opened."""
        if self._page is None:
            raise BrowserNotStartedError(
                "open_browser() must be called before using the page."
            )
        return self._page

    def close(self) -> None:
        """Tear down page, context, browser and the playwright driver."""
        for closer in (self._context, self._browser):
            try:
                if closer is not None:
                    closer.close()
            except PlaywrightError:
                pass
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except PlaywrightError:
                pass
        self._page = self._context = self._browser = self._playwright = None

    # Context-manager sugar so callers can `with BrowserController() as c:`.
    def __enter__(self) -> "BrowserController":
        self.open_browser()
        return self

    def __exit__(self, *exc) -> None:
        self.close()
