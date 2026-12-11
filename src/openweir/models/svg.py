"""SVG images fetched from elsewhere, drawn only when they draw shapes and nothing else, and not
many of them: the region flags (models/flags.py) and the providers' logos (models/provider/
directory.py). A part an image refers to is drawn again each time, and parts that refer to
parts make a few hundred bytes take minutes to draw."""

from __future__ import annotations

import re
from xml.etree import ElementTree

# The most shapes and groups an image may draw, counting a part each time something draws it
# again: a <use>, another link or a url(#…) such as a mask; the most detailed flags draw a few
# hundred.
MAX_DRAWN = 2000
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_PART = re.compile(r"url\(\s*[\"']?\s*#([^\"')\s]+)")

# What an image must not hold: anything that runs, embeds or reaches out. Shapes with fills
# and masks refer only to their own parts ("url(#a)").
_REFUSED = re.compile(
    r"<\s*(?:script|foreignobject|image|iframe|object|embed|style|!)"
    r"|\son[a-z]+\s*="
    r"|href\s*+=\s*+[\"']?+\s*+(?!#)"
    r"|url\(\s*+[\"']?+\s*+(?!#)",
    re.IGNORECASE,
)


def drawable(body: bytes, max_bytes: int) -> bool:
    """Whether ``body`` is an SVG of at most ``max_bytes`` that only draws shapes: no script,
    embedded document, image, style sheet, event handler or link outside itself."""
    if not body or len(body) > max_bytes:
        return False
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if not text.lstrip().startswith("<svg") or _REFUSED.search(text) is not None:
        return False
    try:
        return _drawn(ElementTree.fromstring(text)) <= MAX_DRAWN
    except ElementTree.ParseError, RecursionError, ValueError:
        return False


def _drawn(root: ElementTree.Element) -> int:
    """How many elements drawing ``root`` takes, each part counted each time an element refers
    to it; ValueError for a part that refers to itself, however indirectly."""
    parts = {element.get("id"): element for element in root.iter() if element.get("id")}
    drawn: dict[int, int] = {}
    open_: set[int] = set()

    def count(element: ElementTree.Element) -> int:
        key = id(element)
        if key in drawn:
            return drawn[key]
        if key in open_:
            raise ValueError("a part draws itself")
        open_.add(key)
        total = 1 + sum(count(child) for child in element)
        href = element.get("href") or element.get(_XLINK_HREF) or ""
        referred = [href.removeprefix("#")] if href.startswith("#") else []
        for value in element.attrib.values():
            referred += _PART.findall(value)
        for name in referred:
            if (part := parts.get(name)) is not None:
                total += count(part)
        open_.discard(key)
        drawn[key] = total
        if total > MAX_DRAWN:
            raise ValueError("too much to draw")
        return total

    return count(root)
