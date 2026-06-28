"""Phase 2 test: Set-of-Marks element grounding on the target page.

Detects interactive elements in the viewport, draws numbered boxes, saves the
annotated screenshot, and prints the text element list the model will see.
Visually confirm that the Bug Title input and Description textarea get labeled.

Run: python test_phase2_grounding.py
"""

from __future__ import annotations

from config import SCREENSHOTS_DIR, settings
from browser.controller import BrowserController
from browser.element_detector import build_set_of_marks, format_element_list


def main() -> None:
    controller = BrowserController(headless=settings.headless)
    page = controller.open_browser()
    try:
        controller.navigate_to_url(settings.target_url)

        # Bring the first form into view so its fields land in the viewport.
        page.locator("textarea[name='description']").scroll_into_view_if_needed()
        page.wait_for_timeout(500)

        out = SCREENSHOTS_DIR / "phase2_set_of_marks.png"
        annotated, elements = build_set_of_marks(page, save_path=out)
        print(f"annotated screenshot -> {out}  ({len(annotated)} bytes)")
        print(f"detected {len(elements)} interactive elements:\n")
        print(format_element_list(elements))

        # Sanity: the two target fields must be detected and grounded.
        names = {e.name for e in elements}
        ok = "title" in names and "description" in names
        title = next((e for e in elements if e.name == "title"), None)
        desc = next((e for e in elements if e.name == "description"), None)
        if title:
            print(f"\ntitle field grounded at ({title.x}, {title.y}) as [{title.id}]")
        if desc:
            print(f"description grounded at ({desc.x}, {desc.y}) as [{desc.id}]")
        print("\nPHASE 2", "PASS ✅" if ok else "FAIL ❌")
    finally:
        controller.close()


if __name__ == "__main__":
    main()
