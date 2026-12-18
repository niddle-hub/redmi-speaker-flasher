import ast
import os
import re
import string
from pathlib import Path

import pytest

from redmi_flasher import i18n
from redmi_flasher.i18n import EN, RU, detect_lang, get_lang, set_lang, t

SRC = Path(__file__).resolve().parent.parent / "src" / "redmi_flasher"


def _fields(s):
    return {name for _, name, _, _ in string.Formatter().parse(s) if name is not None}


def test_catalogues_have_the_same_keys():
    assert set(EN) == set(RU)
    assert i18n.LANGUAGES == ("en", "ru")


def test_placeholders_match_between_languages():
    for key in EN:
        assert _fields(EN[key]) == _fields(RU[key]), f"placeholders differ for {key}"


def test_no_empty_messages():
    for table in (EN, RU):
        for key, value in table.items():
            assert isinstance(value, str) and value.strip(), key


def _literal_calls():
    """Every t("key", ...) call with a literal key in the package."""
    found = {}
    for path in SRC.glob("*.py"):
        if path.name in ("i18n.py",):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "t":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    found.setdefault(node.args[0].value, []).append(path.name)
    return found


def test_every_literal_key_used_in_code_exists():
    missing = {k: v for k, v in _literal_calls().items() if k not in EN}
    assert missing == {}


def test_format_strings_used_in_code_are_valid():
    import inspect

    for key, files in _literal_calls().items():
        for fname in files:
            pass
    # every key formats cleanly with dummy values for all of its fields
    for table in (EN, RU):
        for key, value in table.items():
            fields = _fields(value)
            if not fields:
                continue
            kwargs = {}
            for f in fields:
                fmt = ""
                for _, name, spec, _ in string.Formatter().parse(value):
                    if name == f and spec:
                        fmt = spec
                if fmt and fmt[-1] in "dfxX":
                    kwargs[f] = 1
                else:
                    kwargs[f] = "x"
            try:
                value.format(**kwargs)
            except Exception as ex:  # noqa: BLE001
                pytest.fail(f"{key}: {ex}")


def test_dynamic_key_prefixes_exist():
    for kind in ("noremind", "remind", "file"):
        assert f"fw.kind.{kind}" in EN
    for code in (1, 2, 3, 4, 5, 6):
        assert f"ui.hint.{code}" in EN
        assert f"ui.hint.{code}" in RU


def test_detect_lang_env_override(monkeypatch):
    monkeypatch.setenv("REDMI_FLASHER_LANG", "ru")
    assert detect_lang() == "ru"
    monkeypatch.setenv("REDMI_FLASHER_LANG", "EN")
    assert detect_lang() == "en"
    monkeypatch.setenv("REDMI_FLASHER_LANG", "de")
    assert detect_lang() in ("ru", "en")  # unknown override -> system language


def test_set_lang_and_fallback():
    try:
        assert set_lang("ru") == "ru"
        assert get_lang() == "ru"
        assert "Колонка" in t("err.device_not_found")
        assert set_lang("en") == "en"
        assert "Speaker" in t("err.device_not_found")
        assert set_lang("xx") == "en"       # unknown language ignored
        assert t("no.such.key") == "no.such.key"
        assert t("log.done", seconds=2.345).endswith("s.")
        assert set_lang("RU") == "ru"
    finally:
        set_lang("en")


def test_default_language_does_not_depend_on_locale_module():
    old = os.environ.pop("REDMI_FLASHER_LANG", None)
    try:
        assert detect_lang() in ("ru", "en")
    finally:
        if old is not None:
            os.environ["REDMI_FLASHER_LANG"] = old
