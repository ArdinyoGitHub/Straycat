"""Cover art for games that have none: the Straycat logo, coloured after the game's name."""

import colorsys
import hashlib
import html
import os
import re

from lutris import settings

# The logo's background stripes, lightest first
STRIPES = ("#f2c9a0", "#e8b385", "#dc9d6c", "#cb8759", "#b4734b", "#9a603f")
SKIPPED_WORDS = {"a", "an", "the"}

CAT = """    <path fill="#050505" d="M42 92 L36 130 H92 L86 92 Z"/>
    <path fill="#050505" d="M32 12 L49 43 Q64 39 79 43 L96 12 L106 56 Q111 66 108 75 L100 77 L103 83 L93 86 L93 91 Q80 100 64 100 Q48 100 35 91 L35 86 L25 83 L28 77 L20 75 Q17 66 22 56 Z"/>
    <g fill="none" stroke="#ffffff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round">
      <path d="M36 67 Q45 56 54 67"/><path d="M74 67 Q83 56 92 67"/>
      <path d="M36 67 L24 68"/><path d="M92 67 L104 68"/>
      <path stroke-width="3.5" d="M54 82 Q59 88 64 82 Q69 88 74 82"/>
    </g>
    <path fill="#ffffff" stroke="#ffffff" stroke-width="3" stroke-linejoin="round" d="M59.5 74 H68.5 L64 79 Z"/>
    <path fill="#ffffff" stroke="#ffffff" stroke-width="3" stroke-linejoin="round" d="M64 108 L52 102 V115 L64 109 L76 115 V102 Z"/>
"""


def key_word(name: str) -> str:
    """The first telling word of a name, so the games of a series share a colour."""
    words = re.findall(r"\w+", html.unescape(name or "").casefold())
    return next((w for w in words if w not in SKIPPED_WORDS), words[0] if words else "")


def hue(name: str) -> int:
    digest = hashlib.md5(key_word(name).encode()).digest()
    return int.from_bytes(digest[:2], "big") % 360


def tint(color: str, degrees: int) -> str:
    """'color' with its hue replaced, keeping lightness and saturation."""
    red, green, blue = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    _hue, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
    channels = colorsys.hls_to_rgb(degrees / 360, lightness, saturation)
    return "#" + "".join("%02x" % round(c * 255) for c in channels)


def svg(degrees: int, width: int, height: int) -> str:
    stripes = "".join(
        '<rect x="%d" y="-60" width="26" height="250" fill="%s"/>' % (-64 + 26 * i, tint(color, degrees))
        for i, color in enumerate(STRIPES)
    )
    logo = (
        '<clipPath id="c"><circle cx="64" cy="64" r="62"/></clipPath>'
        '<g clip-path="url(#c)"><g transform="rotate(45 64 64)">%s</g>%s</g>' % (stripes, CAT)
    )
    if width == height:  # icons are the bare logo
        background, size, x, y = "", width, 0.0, 0.0
    else:
        background = (
            '<linearGradient id="b" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s"/></linearGradient>'
            '<rect width="%d" height="%d" fill="url(#b)"/>'
        ) % (tint("#4a2f1f", degrees), tint("#140c08", degrees), width, height)
        size = min(width, height) * 0.74
        x = (width - size) / 2
        # Tall covers keep the lower part free for a title
        y = (height - size) * (0.36 if height > width else 0.5)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">%s'
        '<g transform="translate(%.2f %.2f) scale(%.4f)">%s</g></svg>'
    ) % (width, height, background, x, y, size / 128, logo)


def path(name: str, size) -> str:
    """An SVG file holding the placeholder for 'name' at 'size', created on first use."""
    width, height = int(size[0]), int(size[1])
    degrees = hue(name)
    folder = os.path.join(settings.CACHE_DIR, "placeholders")
    target = os.path.join(folder, "%d-%dx%d.svg" % (degrees, width, height))
    if not os.path.exists(target):
        os.makedirs(folder, exist_ok=True)
        with open(target + ".tmp", "w", encoding="utf-8") as svg_file:
            svg_file.write(svg(degrees, width, height))
        os.replace(target + ".tmp", target)
    return target
