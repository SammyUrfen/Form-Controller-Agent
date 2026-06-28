"""Set-of-Marks element grounding.

This is the heart of the agent's "intelligence". Instead of asking a mid-size
vision model to guess pixel coordinates from a raw screenshot (unreliable —
clicks miss), we:

  1. Query the live DOM for visible, interactive elements that lie inside the
     current viewport, reading their exact bounding boxes from the browser.
  2. Draw a numbered box over each one on top of the screenshot (Pillow).
  3. Hand the model the annotated image *plus* a short text list of the same
     numbered elements.

The model only has to pick an element *number*; our code already knows that
number's pixel-perfect center from the DOM query. So ``click_on_screen(x, y)``
receives coordinates computed by code, not guessed by the model. This is how
Browser Use grounds its actions, and it's what makes a small model reliable.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Optional

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import Page

# JavaScript that walks the DOM and returns every visible, interactive element
# intersecting the viewport, with its bounding box and a best-effort label.
_DETECT_JS = r"""
() => {
    const SELECTOR = [
        'input:not([type=hidden])', 'textarea', 'select', 'button', 'a[href]',
        '[role=button]', '[role=checkbox]', '[role=radio]', '[role=switch]',
        '[role=combobox]', '[contenteditable=true]'
    ].join(',');

    const vw = window.innerWidth, vh = window.innerHeight;
    const seen = new Set();
    const out = [];

    const labelFor = (el) => {
        // 1) explicit <label for=id> or wrapping <label>
        if (el.id) {
            const l = document.querySelector(`label[for="${el.id}"]`);
            if (l && l.innerText.trim()) return l.innerText.trim();
        }
        const wrap = el.closest('label');
        if (wrap && wrap.innerText.trim()) return wrap.innerText.trim();
        // 2) aria-label / aria-labelledby
        if (el.getAttribute('aria-label')) return el.getAttribute('aria-label').trim();
        const labelledby = el.getAttribute('aria-labelledby');
        if (labelledby) {
            const t = document.getElementById(labelledby);
            if (t && t.innerText.trim()) return t.innerText.trim();
        }
        // 3) shadcn/RHF pattern: the FormLabel is a sibling within the form-item
        const item = el.closest('[data-slot="form-item"]');
        if (item) {
            const fl = item.querySelector('label, [data-slot="form-label"]');
            if (fl && fl.innerText.trim()) return fl.innerText.trim();
        }
        // 4) placeholder, then visible text
        if (el.getAttribute('placeholder')) return el.getAttribute('placeholder').trim();
        if (el.innerText && el.innerText.trim()) return el.innerText.trim();
        return '';
    };

    document.querySelectorAll(SELECTOR).forEach((el) => {
        if (seen.has(el)) return;
        seen.add(el);

        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden' ||
            parseFloat(style.opacity) === 0) return;
        if (el.disabled) return;

        const r = el.getBoundingClientRect();
        if (r.width < 4 || r.height < 4) return;

        // Must intersect the viewport (the screenshot only shows the viewport).
        if (r.bottom <= 0 || r.top >= vh || r.right <= 0 || r.left >= vw) return;

        // Is this a free-text field the agent can type into? If so, capture its
        // current value so the agent can see which fields are still empty.
        const tagLower = el.tagName.toLowerCase();
        const TEXT_TYPES = new Set(['text','email','search','url','tel','password',
            'number','date','datetime-local','month','week','time','']);
        const typeLower = (el.getAttribute('type') || 'text').toLowerCase();
        const isText = tagLower === 'textarea' ||
            (tagLower === 'input' && TEXT_TYPES.has(typeLower)) ||
            el.getAttribute('contenteditable') === 'true';
        let value = null;
        if (isText) {
            value = (tagLower === 'input' || tagLower === 'textarea')
                ? (el.value || '')
                : (el.innerText || '');
        }

        out.push({
            tag: tagLower,
            type: el.getAttribute('type'),
            name: el.getAttribute('name'),
            placeholder: el.getAttribute('placeholder'),
            label: labelFor(el).slice(0, 80),
            x: Math.round(r.left + r.width / 2),
            y: Math.round(r.top + r.height / 2),
            left: Math.round(r.left), top: Math.round(r.top),
            width: Math.round(r.width), height: Math.round(r.height),
            fillable: isText,
            value: value,
        });
    });
    return out;
}
"""

# Distinct colors cycled across boxes so adjacent elements are easy to tell apart.
_BOX_COLORS = [
    (255, 64, 64), (64, 160, 255), (40, 190, 90), (200, 80, 220),
    (255, 150, 0), (0, 190, 190), (220, 40, 120), (120, 100, 240),
]


@dataclass
class Element:
    """One grounded, clickable element with its DOM-derived geometry."""

    id: int
    tag: str
    label: str
    x: int  # viewport-relative center, ready for click_on_screen
    y: int
    left: int
    top: int
    width: int
    height: int
    type: Optional[str] = None
    name: Optional[str] = None
    placeholder: Optional[str] = None
    fillable: bool = False
    value: Optional[str] = None

    def describe(self) -> str:
        """One-line text description shown to the model alongside the image.

        Crucially includes ``center=(x,y)`` — the code-computed click target —
        so the model relays exact coordinates to ``click_on_screen`` rather than
        guessing pixels from the image. For text fields it also shows the current
        value (or ``EMPTY``) so the model can tell which fields still need filling.
        """
        parts = [f"[{self.id}]", self.tag]
        if self.type:
            parts.append(f"type={self.type}")
        if self.name:
            parts.append(f"name={self.name!r}")
        if self.label:
            parts.append(f"label={self.label!r}")
        elif self.placeholder:
            parts.append(f"placeholder={self.placeholder!r}")
        if self.fillable:
            current = (self.value or "").strip()
            if current:
                preview = current if len(current) <= 40 else current[:37] + "..."
                parts.append(f"value={preview!r}")
            else:
                parts.append("EMPTY")
        parts.append(f"center=({self.x},{self.y})")
        return " ".join(parts)


def detect_elements(page: Page) -> list[Element]:
    """Return the numbered, viewport-visible interactive elements."""
    raw = page.evaluate(_DETECT_JS)
    elements: list[Element] = []
    for i, e in enumerate(raw, start=1):
        elements.append(
            Element(
                id=i,
                tag=e["tag"],
                label=e.get("label") or "",
                x=e["x"], y=e["y"],
                left=e["left"], top=e["top"],
                width=e["width"], height=e["height"],
                type=e.get("type"),
                name=e.get("name"),
                placeholder=e.get("placeholder"),
                fillable=bool(e.get("fillable")),
                value=e.get("value"),
            )
        )
    return elements


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Best-effort bold-ish font; fall back to Pillow's bitmap default."""
    for path in (
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def annotate(png_bytes: bytes, elements: list[Element]) -> bytes:
    """Draw a numbered box over each element; return annotated PNG bytes."""
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    draw = ImageDraw.Draw(img)
    font = _load_font(15)

    for el in elements:
        color = _BOX_COLORS[(el.id - 1) % len(_BOX_COLORS)]
        x0, y0 = el.left, el.top
        x1, y1 = el.left + el.width, el.top + el.height
        draw.rectangle([x0, y0, x1, y1], outline=color, width=2)

        # Number tag in a filled chip at the top-left corner of the element.
        tag = str(el.id)
        tb = draw.textbbox((0, 0), tag, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        pad = 3
        lx1, ly1 = x0 + tw + 2 * pad, y0 + th + 2 * pad
        draw.rectangle([x0, y0, lx1, ly1], fill=color)
        draw.text((x0 + pad, y0 + pad - tb[1]), tag, fill=(255, 255, 255), font=font)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def format_element_list(elements: list[Element]) -> str:
    """Render the text list of elements that accompanies the annotated image.

    Prepends a one-line summary of how many text fields are in view and how many
    are still EMPTY, so the agent can decide at a glance whether more filling is
    needed in the current viewport.
    """
    if not elements:
        return "(no interactive elements detected in the current viewport)"
    fillable = [el for el in elements if el.fillable]
    empty = [el for el in fillable if not (el.value or "").strip()]
    summary = f"({len(fillable)} text field(s) in view, {len(empty)} still EMPTY)"
    return summary + "\n" + "\n".join(el.describe() for el in elements)


def build_set_of_marks(
    page: Page, save_path=None
) -> tuple[bytes, list[Element]]:
    """Take a screenshot, detect elements, annotate, and return both.

    Returns ``(annotated_png_bytes, elements)``. ``elements`` is the lookup
    table: each Element's ``id`` is what the model picks, and its ``x``/``y``
    are the exact coordinates to feed ``click_on_screen``.
    """
    raw_png = page.screenshot(full_page=False)
    elements = detect_elements(page)
    annotated = annotate(raw_png, elements)
    if save_path is not None:
        from pathlib import Path

        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        Path(save_path).write_bytes(annotated)
    return annotated, elements
