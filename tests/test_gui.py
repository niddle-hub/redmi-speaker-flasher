import pytest

from redmi_flasher import gui
from redmi_flasher.i18n import set_lang, t


@pytest.fixture(autouse=True)
def _lang():
    set_lang("en")
    yield
    set_lang("en")


def test_format_status_all_states_en():
    assert gui.format_status({"state": "app"}) == t("ui.status_app")
    assert "HidUsb" in gui.format_status({"state": "bootloader", "transport": "hid", "driver": "HidUsb"})
    assert "WinUSB" in gui.format_status({"state": "bootloader", "transport": "winusb", "driver": "WinUSB"})
    other = gui.format_status({"state": "bootloader", "transport": None, "driver": "libusbK"})
    assert "libusbK" in other
    assert gui.format_status({"state": "absent"}) == t("ui.status_absent")
    # unknown/empty state is treated like absent, never crashes the polling loop
    assert gui.format_status({}) == t("ui.status_absent")


def test_format_status_russian():
    set_lang("ru")
    assert "рабочем режиме" in gui.format_status({"state": "app"})
    assert "HidUsb" in gui.format_status({"state": "bootloader", "transport": "hid"})
    assert "libusbK" in gui.format_status({"state": "bootloader", "driver": "libusbK"})
    assert "не найдена" in gui.format_status({"state": "absent"})


def test_hint_codes_have_texts_in_both_languages():
    from redmi_flasher.i18n import EN, RU
    assert gui.HINT_CODES == (1, 2, 3, 4, 5, 6)
    for code in gui.HINT_CODES:
        assert f"ui.hint.{code}" in EN and f"ui.hint.{code}" in RU


def test_gui_module_imports_without_creating_a_window():
    # tkinter is imported lazily inside main(); importing the module must be side-effect free.
    assert callable(gui.main)
    assert callable(gui.format_status)


def test_theme_palettes_share_tokens_and_light_values():
    from redmi_flasher import theme
    assert set(theme.LIGHT) == set(theme.DARK)
    assert theme.palette(False) is theme.LIGHT
    assert theme.palette(True) is theme.DARK
    # Astryx neutral theme: light body/surface and accent, dark body/surface
    assert theme.LIGHT["body"] == "#F1F4F7"
    assert theme.DARK["body"] == "#111112"
    assert theme.LIGHT["accent"] == "#0064E0"


def test_status_tone_maps_speaker_states():
    from redmi_flasher import theme
    assert theme.status_tone({"state": "app"}) == "success"
    assert theme.status_tone({"state": "bootloader", "transport": "hid"}) == "accent"
    assert theme.status_tone({"state": "bootloader", "transport": "winusb"}) == "accent"
    assert theme.status_tone({"state": "bootloader", "transport": None, "driver": "libusbK"}) == "error"
    assert theme.status_tone({"state": "absent"}) == "neutral"
    assert theme.status_tone({}) == "neutral"
    assert theme.status_tone(None) == "neutral"
