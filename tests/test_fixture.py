"""Checks against an excerpt of a real, successful flash log (first hardware flash, 2026-12-19).

The excerpt documents the protocol as it really happened over WinUSB (the WinUSB and HidUsb transports carry
the same reports), the exact erase/pause timings, and the "speaker did not come back after 30 s" ending.
"""

import re
from pathlib import Path

from redmi_flasher.protocol import code_erase_ms, const_erase_ms

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "flash_success_excerpt.log"
TS = re.compile(r"^(\d\d):(\d\d):(\d\d)\.(\d{3}) ")


def _lines():
    return FIXTURE.read_text(encoding="utf-8").splitlines()


def _ts(line):
    m = TS.match(line)
    assert m, line
    h, mnt, s, ms = (int(x) for x in m.groups())
    return h * 3600000 + mnt * 60000 + s * 1000 + ms


def test_fixture_is_packaged_as_utf8_crlf_free_text():
    raw = FIXTURE.read_bytes()
    assert b"\r\n" not in raw
    raw.decode("utf-8")


def test_fixture_every_line_has_a_timestamp():
    lines = _lines()
    assert len(lines) == 86
    assert all(TS.match(line) for line in lines)


def test_fixture_header_and_plan_match_protocol():
    text = "\n".join(_lines())
    assert "noremind.mvax  (1263405 байт), CRC16 0x0141" in text
    assert "FlashBoot: 0x12620 байт" in text and "прикладной код с 0x20000" in text
    assert "Code к записи: 0xdd0c8 байт = 222 блоков" in text
    assert "Const к записи: 0x37000 байт = 55 блоков, адрес 0x1c7000" in text
    # Plan answer: flags 55 55 ff ff = write Code and Const, never FlashBoot.
    assert "63 78 78 78 00 00 00 00 55 55 ff ff" in text
    assert "загрузчик просит записать: Code, Const" in text
    assert "err=121" in text and "данные=да" in text  # bug #1: timeout but the buffer has the answer


def test_fixture_erase_waits_equal_our_formulas():
    lines = _lines()
    code_wait = [line for line in lines if "стирание Code" in line][0]
    const_wait = [line for line in lines if "стирание Const" in line][0]
    assert f"жду {code_erase_ms(222)} мс" in code_wait
    assert f"жду {const_erase_ms(55)} мс" in const_wait
    assert "444" in code_wait and "165" in const_wait


def test_fixture_measured_silence_after_erase_is_bounded():
    lines = _lines()
    # index of the erase line, then the first SET_REPORT of block 1 right after it
    i_code = next(i for i, l in enumerate(lines) if "стирание Code" in l)
    i_code_tx = next(i for i in range(i_code + 1, len(lines)) if "SET_REPORT Code блок 1 пакет 0" in lines[i])
    gap = _ts(lines[i_code_tx]) - _ts(lines[i_code])
    assert 400 <= gap <= 900, gap  # 444 ms wait + ~30 ms wake-up + ~5 ms packet; far below the ~1 s watchdog

    i_const = next(i for i, l in enumerate(lines) if "стирание Const" in l)
    i_const_tx = next(i for i in range(i_const + 1, len(lines)) if "SET_REPORT Const блок 1 пакет 0" in lines[i])
    gap_c = _ts(lines[i_const_tx]) - _ts(lines[i_const])
    assert 150 <= gap_c <= 700, gap_c  # 165 ms wait; the first packet after Const erase took 227 ms on hardware


def test_fixture_block_order_starts_with_block_1_not_0():
    lines = _lines()
    code_pkts = [l for l in lines if "SET_REPORT Code блок" in l]
    assert code_pkts[0].endswith("SET_REPORT Code блок 1 пакет 0") or "блок 1 пакет 0" in code_pkts[0]
    assert any("блок 2 пакет 15" in l for l in code_pkts)
    assert not any("блок 0 " in l for l in code_pkts[:32])
    assert len([l for l in code_pkts if "блок 1 пакет" in l]) == 16
    assert len([l for l in code_pkts if "блок 2 пакет" in l]) == 16


def test_fixture_block_confirmation_and_timings():
    lines = _lines()
    # Confirmation byte is taken from the echoed first packet: byte 8 becomes 0x55.
    conf = [l for l in lines if "GET_REPORT Code блок 1 (200 мс)" in l][0]
    assert "55 c2 e3" in conf and "err=121" in conf and "данные=да" in conf
    # Const starts only after reopen + a second plan, 3500 ms after Code finished.
    i_done = next(i for i, l in enumerate(lines) if "Раздел Code записан и подтверждён" in l)
    i_reopen = next(i for i, l in enumerate(lines) if "Переоткрываю загрузчик" in l)
    assert _ts(lines[i_reopen]) - _ts(lines[i_done]) == 3500 or abs(_ts(lines[i_reopen]) - _ts(lines[i_done]) - 3525) <= 60
    assert sum("Отправляю план прошивки" in l for l in lines) == 2


def test_fixture_final_upinfo_and_missing_speaker():
    lines = _lines()
    up = [l for l in lines if "SET_REPORT upinfo" in l][0]
    assert "[75 70 69 6e 66 6f 00 00 6f 6b 00" in up
    assert "err=31" in up
    assert any("ушла в перезагрузку" in l for l in lines)
    assert "Колонка не появилась за 30 с" in lines[-1]
    # 30 s boot wait measured in the log
    assert 29900 <= _ts(lines[-1]) - _ts([l for l in lines if "upinfo try2" in l][0]) <= 30600
