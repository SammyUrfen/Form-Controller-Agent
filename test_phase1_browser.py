"""Phase 1 manual test: prove the browser tool layer works end-to-end.

No LLM involved. This drives the seven primitives directly to fill the target
form using coordinates discovered from the DOM (the "hardcoded coordinate"
path), proving the mechanical click+type pipeline works before any model
uncertainty is layered on top.

Run: python test_phase1_browser.py
"""

from __future__ import annotations

from config import SCREENSHOTS_DIR, settings
from browser.controller import BrowserController
from browser import tools

TARGET = settings.target_url


def discover_field_centers(page) -> dict:
    """Return viewport-relative centers of the title + description fields.

    Stands in for a human reading coordinates off the screen. We scroll the
    first form into view first so its fields sit inside the viewport.
    """
    # Scroll the *lower* field (description) into view: this brings both the
    # description and the title (just above it) fully inside the viewport.
    page.locator("textarea[name='description']").scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    return page.evaluate(
        """() => {
            const out = {};
            const t = document.querySelector("input[name='title']");
            const d = document.querySelector("textarea[name='description']");
            for (const [k, e] of [["title", t], ["description", d]]) {
                if (!e) continue;
                const r = e.getBoundingClientRect();
                out[k] = {x: Math.round(r.x + r.width / 2),
                          y: Math.round(r.y + r.height / 2)};
            }
            return out;
        }"""
    )


def read_values(page) -> dict:
    return page.evaluate(
        """() => ({
            title: (document.querySelector("input[name='title']")||{}).value || "",
            description: (document.querySelector("textarea[name='description']")||{}).value || ""
        })"""
    )


def main() -> None:
    controller = BrowserController(headless=settings.headless)
    print("[1] open_browser")
    page = controller.open_browser()
    try:
        print("[2] navigate_to_url ->", TARGET)
        print("   ", controller.navigate_to_url(TARGET))

        print("[3] take_screenshot (initial)")
        png = tools.take_screenshot(page, SCREENSHOTS_DIR / "phase1_initial.png")
        print(f"    captured {len(png)} bytes -> screenshots/phase1_initial.png")

        print("[4] scroll the first form into view")
        centers = discover_field_centers(page)
        print("    field centers:", centers)
        tools.take_screenshot(page, SCREENSHOTS_DIR / "phase1_form_in_view.png")

        print("[5] click_on_screen -> Bug Title field, then send_keys")
        tools.click_on_screen(page, centers["title"]["x"], centers["title"]["y"])
        print("   ", tools.send_keys(page, "Login button unresponsive on mobile Safari"))

        print("[6] click_on_screen -> Description field, then send_keys")
        tools.click_on_screen(page, centers["description"]["x"], centers["description"]["y"])
        desc = ("Tapping the login button on iOS Safari does nothing; no network "
                "request fires and no error is shown. Works fine on desktop Chrome.")
        print("   ", tools.send_keys(page, desc))

        print("[7] double_click demo (select a word in the title field)")
        tools.double_click(page, centers["title"]["x"], centers["title"]["y"])

        tools.take_screenshot(page, SCREENSHOTS_DIR / "phase1_filled.png")
        print("    saved screenshots/phase1_filled.png")

        values = read_values(page)
        print("\n--- RESULT ---")
        print("title       :", repr(values["title"]))
        print("description :", repr(values["description"]))
        ok = bool(values["title"].strip()) and bool(values["description"].strip())
        print("\nPHASE 1", "PASS ✅" if ok else "FAIL ❌")
    finally:
        controller.close()


if __name__ == "__main__":
    main()
