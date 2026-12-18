import os
import re

from redmi_flasher import logbook, paths
from redmi_flasher.logbook import Logbook


def test_logbook_writes_sink_and_file(tmp_path):
    seen = []
    lb = Logbook(prefix="unit", log_dir=str(tmp_path), sink=seen.append)
    try:
        lb.info("hello")
        lb.debug("  SET_REPORT packet [00 11]")
        lb.note("ERROR: boom")
    finally:
        lb.close()
    assert seen == ["hello"]  # debug and note stay out of the sink
    assert os.path.basename(lb.path).startswith("unit_") and lb.path.endswith(".log")
    lines = open(lb.path, encoding="utf-8").read().splitlines()
    assert len(lines) == 3
    assert all(re.match(r"^\d\d:\d\d:\d\d\.\d{3} ", line) for line in lines)
    assert lines[0].endswith(" hello")
    assert lines[1].endswith("   SET_REPORT packet [00 11]")
    assert lines[2].endswith("ERROR: boom")


def test_logbook_uses_unique_files_and_appends(tmp_path):
    a = Logbook(prefix="p", log_dir=str(tmp_path))
    a.info("one")
    a.close()
    b = Logbook(prefix="p", log_dir=str(tmp_path))
    b.info("two")
    b.close()
    # Same second -> same name, opened in append mode; no line is lost.
    text = open(a.path, encoding="utf-8").read()
    assert "one" in text and "two" in text


def test_logbook_falls_back_to_temp_when_dir_is_unwritable(tmp_path, monkeypatch):
    fb = tmp_path / "fallback"
    monkeypatch.setattr(logbook.tempfile, "gettempdir", lambda: str(fb))
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    lb = Logbook(prefix="fb", log_dir=str(blocker), sink=None)
    try:
        lb.info("still works")
        assert lb.dir == str(fb / paths.APP_DIR_NAME / "logs")
        assert lb.path.startswith(lb.dir)
        assert "still works" in open(lb.path, encoding="utf-8").read()
    finally:
        lb.close()


def test_logbook_never_raises_when_file_cannot_be_written(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    # Both the requested directory and the fallback (<tmp>/redmi-speaker-flasher/logs) are unwritable:
    # the fallback path would be created *inside* a regular file.
    monkeypatch.setattr(logbook.tempfile, "gettempdir", lambda: str(blocker))
    lb = Logbook(prefix="x", log_dir=str(blocker))
    lb.info("no file, no problem")
    lb.debug("x")
    lb.close()
    lb.close()
    assert lb.path == ""


def test_logbook_context_manager(tmp_path):
    seen = []
    with Logbook(prefix="ctx", log_dir=str(tmp_path), sink=seen.append) as lb:
        lb.info("inside")
    assert seen == ["inside"]
    assert lb._f is None


def test_paths_respect_env(monkeypatch, tmp_path):
    monkeypatch.setenv("REDMI_FLASHER_DATA_DIR", str(tmp_path / "data"))
    assert paths.data_dir() == os.path.abspath(str(tmp_path / "data"))
    assert paths.logs_dir().endswith(os.path.join("data", "logs"))
    assert paths.firmware_dir().endswith(os.path.join("data", "firmware"))
