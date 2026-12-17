"""Colour themes the master login can choose (one theme for everybody).

The ready-made themes are in static/css/app.css (html[data-theme="..."]); the swatches here are
only for the theme picker. "custom" is the master's own three colours (menu, main, second); every
other shade is worked out from them by custom_vars(), with text colours chosen so they stay
readable on light or dark picks. Printed documents keep the company's own colours.
"""
import re

THEMES = [
    # key, name, sidebar, main colour, second colour
    ("purple", "Royal Purple", "#4a1463", "#8e24aa", "#d81b60"),
    ("blue", "Ocean Blue", "#133461", "#1e63c4", "#d84315"),
    ("teal", "Teal", "#0a4a42", "#00796b", "#d84315"),
    ("green", "Forest Green", "#174226", "#2e7d32", "#b45309"),
    ("indigo", "Indigo", "#222a66", "#3949ab", "#d81b60"),
    ("maroon", "Maroon", "#520e2e", "#ad1457", "#6a1b9a"),
    ("orange", "Sunset Orange", "#52261a", "#c2410c", "#7b1fa2"),
    ("slate", "Graphite", "#232c32", "#455a64", "#00838f"),
]
CUSTOM = "custom"
KEYS = [t[0] for t in THEMES] + [CUSTOM]
DEFAULT = "purple"
DEFAULT_CUSTOM = {"sidebar": "#4a1463", "primary": "#8e24aa", "accent": "#d81b60"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def theme_list():
    return [{"key": k, "name": n, "sidebar": s, "primary": p, "accent": a} for k, n, s, p, a in THEMES]


def clean(key):
    return key if key in KEYS else DEFAULT


# ------------------------------------------------------------------ the master's own colours
WHITE, BLACK, TEXT = (255, 255, 255), (0, 0, 0), (31, 35, 51)


def clean_hex(value):
    """'#1E63C4' -> '#1e63c4'; anything else -> None (only #rrggbb ever reaches the page)."""
    value = str(value or "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{6}", value):
        value = "#" + value
    return value.lower() if HEX.match(value) else None


def _rgb(value):
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def _hex(rgb):
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def _mix(a, b, amount):
    """Move colour a towards colour b by amount (0..1)."""
    return tuple(x + (y - x) * amount for x, y in zip(a, b))


def _luminance(rgb):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _readable_on_white(rgb, start):
    """The colour darkened (at least `start`) until text in it can be read on white."""
    amount, shade = start, _mix(rgb, BLACK, start)
    while _contrast(shade, WHITE) < 4.5 and amount < 0.95:
        amount += 0.05
        shade = _mix(rgb, BLACK, amount)
    return shade


def _rgba(rgb, alpha):
    return "rgba({}, {}, {}, {})".format(*(round(c) for c in rgb), alpha)


def custom_vars(sidebar, primary, accent):
    """CSS variables for the master's own colours (all values built from checked #rrggbb)."""
    s, p, a = _rgb(sidebar), _rgb(primary), _rgb(accent)
    p600 = _readable_on_white(p, 0.12)
    light_main = _contrast(p, WHITE) < _contrast(p, TEXT)  # e.g. yellow: dark text on buttons
    dark_menu = _contrast(s, WHITE) >= _contrast(s, BLACK)
    return {
        "--primary": _hex(p),
        "--primary-600": _hex(p600),
        "--primary-700": _hex(_mix(p600, BLACK, 0.15)),
        "--primary-50": _hex(_mix(p, WHITE, 0.90)),
        "--primary-hover": _hex(_mix(p, BLACK, 0.10)) if light_main else _hex(p600),
        "--on-primary": _hex(TEXT) if light_main else "#ffffff",
        "--primary-ring": _rgba(p, 0.18),
        "--select-row": _hex(_mix(p, WHITE, 0.82)),
        "--accent": _hex(a),
        "--side-1": _hex(_mix(s, BLACK, 0.20)),
        "--side-2": _hex(s),
        "--side-3": _hex(_mix(s, WHITE, 0.10)),
        "--side-text": _hex(_mix(s, WHITE, 0.88)) if dark_menu else _hex(_mix(s, BLACK, 0.75)),
        "--side-strong": "#ffffff" if dark_menu else _hex(_mix(s, BLACK, 0.88)),
        "--side-hover": "rgba(255, 255, 255, .08)" if dark_menu else "rgba(0, 0, 0, .05)",
        "--side-active": "rgba(255, 255, 255, .16)" if dark_menu else "rgba(0, 0, 0, .09)",
        "--side-line": "rgba(255, 255, 255, .1)" if dark_menu else "rgba(0, 0, 0, .08)",
        "--login-glow-1": _hex(_mix(p, WHITE, 0.82)),
        "--login-glow-2": _hex(_mix(a, WHITE, 0.85)),
        "--login-title": _hex(p600),
    }


def custom_css(colors):
    """<style> body for the custom theme (empty if the colours aren't valid)."""
    values = [clean_hex(colors.get(k)) for k in ("sidebar", "primary", "accent")]
    if not all(values):
        values = [DEFAULT_CUSTOM[k] for k in ("sidebar", "primary", "accent")]
    body = "; ".join(f"{k}: {v}" for k, v in custom_vars(*values).items())
    return f'html[data-theme="custom"] {{ {body}; }}'


def brand_colours(config=None):
    """Main colours of the chosen theme, for pages that carry their own styles: the "can't reach the
    system" page and the error pages (templates/partials/error_style.html)."""
    theme = clean(getattr(config, "theme", DEFAULT)) if config is not None else DEFAULT
    if theme == CUSTOM:
        primary = clean_hex(getattr(config, "custom_primary", "")) or DEFAULT_CUSTOM["primary"]
    else:
        primary = next(p for k, _n, _s, p, _a in THEMES if k == theme)
    p = _rgb(primary)
    p600 = _readable_on_white(p, 0.12)
    light_main = _contrast(p, WHITE) < _contrast(p, TEXT)
    return {"primary": _hex(p), "dark": _hex(_mix(p600, BLACK, 0.15)), "soft": _hex(_mix(p, WHITE, 0.90)),
            "on_primary": _hex(TEXT) if light_main else "#ffffff"}

