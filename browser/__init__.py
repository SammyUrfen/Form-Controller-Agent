"""Browser automation layer: lifecycle controller + the seven tool primitives."""

from .controller import BrowserController
from .element_detector import (
    Element,
    annotate,
    build_set_of_marks,
    detect_elements,
    format_element_list,
)
from .exceptions import (
    BrowserNotStartedError,
    BrowserToolError,
    ElementNotFoundError,
    InteractionError,
    NavigationTimeoutError,
    ScreenshotError,
)
from .tools import (
    click_on_screen,
    double_click,
    press_key,
    scroll,
    send_keys,
    take_screenshot,
)

__all__ = [
    "BrowserController",
    "Element",
    "detect_elements",
    "annotate",
    "format_element_list",
    "build_set_of_marks",
    "BrowserToolError",
    "BrowserNotStartedError",
    "ElementNotFoundError",
    "InteractionError",
    "NavigationTimeoutError",
    "ScreenshotError",
    "take_screenshot",
    "click_on_screen",
    "double_click",
    "send_keys",
    "scroll",
    "press_key",
]
