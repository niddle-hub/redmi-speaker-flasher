"""Astryx-inspired design tokens for the Tkinter GUI.

Values mirror the neutral Astryx theme (@astryxdesign/theme-neutral + @astryxdesign/core):
background-body/surface, text-primary/secondary, border, accent, error and success.
CSS light-dark()/rgba() values are converted to solid #RRGGBB strings that Tk understands.
Spacing follows the 4px spacing scale and radii the element/container scale.
"""

import sys

# Spacing scale (--spacing-1 .. --spacing-6), in pixels.
SP_1, SP_2, SP_3, SP_4, SP_5, SP_6 = 4, 8, 12, 16, 20, 24

# Corner radii (--radius-inner/element/container) from the Astryx core scale.
RADIUS_INNER, RADIUS_ELEMENT, RADIUS_CONTAINER = 4, 8, 12

FONT_FAMILY = "Segoe UI"
FONT_MONO = "Consolas"

LIGHT = {
    "body": "#F1F4F7",
    "surface": "#FFFFFF",
    "surface_hover": "#EEF2F6",
    "field": "#FFFFFF",
    "text_primary": "#0A1317",
    "text_secondary": "#445564",
    "text_disabled": "#A4B0BC",
    "border": "#E2E7EC",
    "border_emphasized": "#CCD3DB",
    "border_control": "#878D95",
    "accent": "#0064E0",
    "accent_hover": "#0058C8",
    "accent_pressed": "#004AA8",
    "accent_muted": "#E3EEFC",
    "on_accent": "#FFFFFF",
    "success": "#0D8626",
    "error": "#E3193B",
    "neutral_muted": "#E9EDF1",
    "track": "#DCE3EA",
}

DARK = {
    "body": "#111112",
    "surface": "#1F1F22",
    "surface_hover": "#2A2B2F",
    "field": "#28292C",
    "text_primary": "#DFE2E5",
    "text_secondary": "#B0B5BB",
    "text_disabled": "#6F747C",
    "border": "#303236",
    "border_emphasized": "#494D53",
    "border_control": "#666A70",
    "accent": "#0171E3",
    "accent_hover": "#2A88EA",
    "accent_pressed": "#015BB5",
    "accent_muted": "#173758",
    "on_accent": "#FFFFFF",
    "success": "#26A756",
    "error": "#F5394F",
    "neutral_muted": "#2E3035",
    "track": "#35373B",
}


def palette(dark=False):
    """Return the token dictionary for the requested colour scheme."""
    return DARK if dark else LIGHT


def detect_dark_mode():
    """Read the Windows app-mode preference; fall back to the light palette."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return int(value) == 0
    except Exception:  # noqa: BLE001 - a missing key simply means the light theme
        return False


def status_tone(state):
    """Map the speaker state dict to a semantic palette tone."""
    if not isinstance(state, dict):
        return "neutral"
    kind = state.get("state")
    if kind == "app":
        return "success"
    if kind == "bootloader":
        return "accent" if state.get("transport") in ("hid", "winusb") else "error"
    return "neutral"


def tone_color(pal, tone):
    """Return the foreground colour for a semantic tone."""
    if tone == "success":
        return pal["success"]
    if tone == "accent":
        return pal["accent"]
    if tone == "error":
        return pal["error"]
    return pal["text_secondary"]
