# Redmi PC Speaker Flasher

**English** | [Русский](README.ru.md) | [中文](README.zh-CN.md)

A small, transparent Windows tool that removes (or restores) the loud startup voice (开机提示音) of the
**Redmi 电脑音箱 (Redmi PC Speaker)** — the Xiaomi USB/Bluetooth desktop speaker with an
**MV-Silicon BP10** chip. No Zadig, no driver installation, no admin rights, no autoloaders.

> One window for humans. One machine-readable CLI for AI agents and scripts.
> The full wire protocol is documented in [docs/protocol.md](docs/protocol.md).

> **Unofficial project.** Not affiliated with Xiaomi, Redmi or MV-Silicon. No vendor binaries or firmware
> images are distributed here: the tool downloads the official Xiaomi archive itself and verifies its
> SHA-256 before flashing anything.

---

## What it does

The speaker plays a voice jingle every time it powers on. There is nothing in Windows to switch it off,
and the official vendor tool (`烧录软件`) is a Windows XP-era GUI that usually gets stuck halfway unless you
first install a custom USB driver with Zadig.

This flasher does the whole job in one click:

| | |
|---|---|
| **One click for humans** | `RedmiSpeakerFlasher-GUI.exe` — plug the speaker in, choose *Without startup voice*, press **FLASH**. About 1 min 45 s. |
| **CLI for agents** | `redmi-flasher --json detect / diag / flash / restore-voice / rename / fw-info` — one JSON object per line, predictable exit codes (see [AGENTS.md](AGENTS.md)). |
| **No Zadig** | On Windows 10/11 the bootloader mode (`0000:2244`) is a standard HID device; the flasher talks to it through the built-in HidUsb driver. If you already installed WinUSB with Zadig, that still works. |
| **Official firmware only** | Downloads the archive from `ics-resources.xiaomi.com`, checks the archive SHA-256 and the firmware SHA-256/CRC16, caches it locally. You can also pass your own `.mvax` file. |
| **Transparent** | Every USB packet and every decision goes into a log file; the GUI shows it in a collapsible panel, the CLI prints it or streams it as JSON events. Error messages are in English and Russian. |
| **Safe by design** | FlashBoot (the recovery bootloader at address 0) is **never** erased or rewritten. The tool refuses to continue if the bootloader even asks for it. A flash interrupted at any moment can simply be repeated. |
| **Rename in Windows** | Changes how the speaker appears in Windows sound settings (no admin rights, applies after replug). |

**Supported hardware:** Redmi 电脑音箱 / Redmi PC Speaker, USB ID `2717:5086`, bootloader `0000:2244`,
firmware container `MVAX` (`MV\xB1\x58`). Other Xiaomi speakers with MV-Silicon chips are **not** tested — only
flash them at your own risk.

**Supported systems:** Windows 10 / 11 (x64). Python 3.9+ only if you run from source.

---

## Quick start (humans)

1. Download `RedmiSpeakerFlasher-GUI.exe` from the [Releases](../../releases) page and run it. (Windows SmartScreen
   may warn about an unsigned executable from a new project — "More info" → "Run anyway", or build it
   yourself from source.)
2. Connect the speaker to the PC with the USB cable (it must be a **data** cable, not charge-only). The status
   line turns green: *in audio mode (2717:5086) — ready to flash*.
   If the speaker is already in bootloader mode (`0000:2244`), it says *ready to flash, no driver needed*.
3. Choose **Without startup voice (official)** and press **FLASH**. Confirm the dialog. Do not unplug the
   speaker while it is flashing; audio is silent for about two minutes.
4. When it says *Done*, the speaker is back in audio mode with the new firmware. Replug the USB cable if
   Windows does not show it immediately.
5. If the tool says *Replug the USB cable*: the firmware **is written**, the speaker just did not restart by
   itself. Unplug and plug the cable — it will start with the new firmware.

To bring the factory voice back, choose **With startup voice (factory)** and press **FLASH** again.

The window language follows Windows (English or Russian); there is a language selector in the top right.
The **Show detailed log** button (and **Open logs folder**) gives you the full packet log.

### From source

```powershell
git clone https://github.com/<you>/redmi-pc-speaker-flasher.git
cd redmi-pc-speaker-flasher
python -m pip install -e .
redmi-flasher-gui          # the GUI
redmi-flasher --help       # the CLI
```

Only the Python standard library is used at runtime (`ctypes`, `tkinter`, `winreg`, `urllib`, `zipfile`).

---

## CLI

The CLI is made for people who like terminals and for AI agents that need machine-readable output. The full
contract (every field, every event, every exit code) is in [AGENTS.md](AGENTS.md); this is the short version:

```powershell
redmi-flasher detect --json
redmi-flasher fw-info --firmware noremind --json
redmi-flasher diag --jump --json
redmi-flasher flash --firmware noremind --json       # remove the startup voice
redmi-flasher restore-voice --json                   # bring the factory voice back (= flash --firmware remind)
redmi-flasher flash --file C:\path\to\custom.mvax --json
redmi-flasher rename --name "Desk Speaker" --dry-run --json
redmi-flasher rename --name "Desk Speaker" --json
```

`--json` and `--lang en|ru` are accepted before or after the subcommand.

With `--json`:

* `detect` prints **one flat JSON object** on stdout (`state`: `app`, `bootloader` or `absent`) and exits 0
  even when the speaker is not connected — inspect `state`.
* every other command prints a stream of JSON lines on stdout:
  `{"event":"log",...}`, `{"event":"progress","percent":...,"text":...}`, then exactly one
  `{"event":"result",...}` or `{"event":"error","exit_code":...,"error_type":...,"message":...}`.
* the human-readable log is echoed to stderr and saved to a log file (its path is in the `log` field).

| Exit code | Meaning |
|---|---|
| 0 | success |
| 1 | other error (protocol error, FlashBoot protection, usage, interrupted by user) |
| 2 | speaker not found (or `diag` without `--jump` while the speaker is in audio mode) |
| 3 | driver / access problem (foreign driver on `0000:2244`, registry access denied) |
| 4 | firmware file error (not MVAX, CRC/SHA-256 mismatch, download failed) |
| 5 | speaker disappeared from USB while writing — safe, run `flash` once more |
| 6 | firmware written, speaker did not start within 30 s — replug the USB cable, then `detect` |

Environment variables: `REDMI_FLASHER_LANG=en|ru` overrides the message language;
`REDMI_FLASHER_DATA_DIR=<dir>` moves the cache, logs and state files.

---

## Where the firmware comes from

The repository contains **no** firmware and no vendor tools. On the first flash the tool downloads the
official archive published by Xiaomi for this model and verifies it:

| Item | Value |
|---|---|
| Archive | `https://ics-resources.xiaomi.com/ics-resources/others/668620d50fb9e85d4a50355f.zip` |
| Archive SHA-256 | `5F75AFD640A36AFF10B04824E9241C896BD57CDB47E9B23A223C2FDDE15775B6` |
| `noremind` — no startup voice | `YM_BT983(N_REMIND)_E08_20240628_V39_1048B2_0x7331.MVAX` · SHA-256 `06F8E6A1662F3C7C5940F1B2189067AA8EE8DA6BC3668567D396E96AFC7F9329` · CRC16 `0x0141` · 1 263 405 bytes |
| `remind` — factory startup voice | `YM_BT983_E08_20240621_V39_1048B2_0xD4E2.MVAX` · SHA-256 `CC553A19C02095950409DE509B0806BE24351052A827090EECE6AD7A086DE7D3` · CRC16 `0x2a88` · 1 263 341 bytes |

Members inside the zip are matched by **content hash**, not by file name (names can be garbled by encoding).
If Xiaomi ever replaces the archive, the tool logs a warning and still extracts only the firmware whose
SHA-256 matches the table above; if nothing matches, it stops with exit code 4 and flashes nothing.

Local cache, logs and state: `%LOCALAPPDATA%\redmi-speaker-flasher\`
(`firmware\`, `logs\`, `renamed_endpoints.json`).

---

## Safety and recovery

* **FlashBoot is never touched.** The firmware image starts with the FlashBoot recovery area; the flasher only
  writes from offset `0x20000` (the application) and the Const region, and aborts before erasing anything if
  the bootloader's plan answer asks for FlashBoot (`answer[11] == 0x55`).
* **Interrupted flash?** Replug the cable if needed, run `detect` and flash again. There is no known way to
  brick the speaker with this tool.
* **Watchdog-aware timing.** After the erase command the bootloader reboots itself if the USB bus stays
  silent for about a second. The flasher therefore sends the erase wait with the exact vendor-compatible
  timing and **no** extra "safety" pauses (this is what makes the widely reported "stops at N%" failures
  disappear).
* **Speaker did not come back after flashing (exit 6)?** The firmware is written and confirmed; unplug and
  replug the USB cable. Do not flash again to "make it start".
* **Foreign driver on `0000:2244`?** The flasher reports exit code 3 with instructions. It never installs,
  replaces or removes drivers. Open Device Manager, uninstall the device with *"Delete the driver software for
  this device"*, replug the speaker — Windows will bind HidUsb again.
* The flasher only ever opens USB devices with VID/PID `2717:5086` (interface MI_04, for the jump command)
  and `0000:2244` (the bootloader). It does not touch keyboards, mice or other HID devices.

More on the protocol, timing constants and why they are what they are: [docs/protocol.md](docs/protocol.md)
and [docs/reverse-engineering.md](docs/reverse-engineering.md).

---

## Rename in Windows

Windows shows the speaker as "Redmi 电脑音箱" in every app. To change that:

* GUI: **Rename in Windows…** (available while the speaker is in audio mode).
* CLI: `redmi-flasher rename --name "Desk Speaker"`.

It edits the display-name property of the speaker's Windows audio endpoints (Render and Capture) in the
registry, which works without administrator rights and without the undocumented PowerShell/`reg.exe` access
problems. The new name appears after the speaker reconnects (unplug/replug the USB cable). This only changes
the Windows display name — the USB descriptor inside the firmware still says "Redmi 电脑音箱".

---

## Building and testing

```powershell
python -m pip install -e ".[dev]"
python -m pytest -q                      # offline tests, mock transports (Windows)
powershell -ExecutionPolicy Bypass -File packaging\build.ps1   # -> release\*.exe + SHA256SUMS.txt
```

The default test suite needs no speaker and no network. To also check the real official archive (opt-in):

```powershell
$env:REDMI_TEST_FIRMWARE_DIR = "D:\redmi-assets"   # folder containing official.zip
python -m pytest -q tests/test_firmware_fetch.py
```

CI (`.github/workflows/ci.yml`) runs the tests on Windows for Python 3.9/3.11/3.13, checks that no
proprietary files are tracked (`packaging/check_no_proprietary.ps1`), builds both executables and attaches
them to a GitHub release when a `v*` tag is pushed.

Releasing: bump `__version__` in `src/redmi_flasher/__init__.py` and `version` in `pyproject.toml`, commit,
then `git tag v1.0.0 && git push --tags`.

---

## Repository layout

```
src/redmi_flasher/        the package (stdlib + ctypes only)
  cli.py                  CLI, JSON event stream, exit codes
  gui.py                  Tkinter one-window GUI
  session.py              shared flow: prepare bootloader, pick transport, flash, diagnose
  bootjump.py             2717:5086 -> 0000:2244 jump feature report
  usb_enum.py             SetupAPI enumeration with a strict VID/PID filter
  transport_hid.py        HidUsb transport (default, no driver install)
  transport_winusb.py     WinUSB transport (if installed earlier)
  protocol.py             FlashBoot protocol, Timing, Flasher, diagnose
  mvax.py                 MVAX parser, CRC16/XMODEM, info packet
  firmware_fetch.py       official archive download, SHA-256, extraction, cache
  rename.py               Windows audio endpoint rename
  i18n.py                 English / Russian message catalogue
tests/                    pytest suite + excerpt of a real successful flash log
docs/protocol.md          wire protocol, timing, firmware format, verification status
docs/reverse-engineering.md  how it was recovered, addresses, tools
tools/re/                 mvdis.py and hidproxy/ (research only, not needed to flash)
packaging/                PyInstaller launchers, build.ps1, proprietary-file guard
.github/workflows/ci.yml  test + build + release
AGENTS.md                 complete contract for AI agents
```

### Verification status (short)

* Bootloader entry from audio mode, WinUSB flash (222 + 55 blocks), rename in Windows: **verified on real
  hardware** (December 2026).
* HidUsb transport (the default Windows driver, no Zadig): implemented and unit-tested; a full flash over
  HidUsb is **not yet re-verified on hardware** by the maintainer (the verified hardware run used WinUSB;
  the protocol bytes are identical on both transports). See [docs/protocol.md](docs/protocol.md#9-verification-status).
* Everything else is covered by offline tests with fake USB transports.

---

## License and disclaimer

MIT — see [LICENSE](LICENSE).

Redmi, Xiaomi and MV-Silicon are trademarks of their respective owners. This is an independent,
community-made interoperability tool; use it at your own risk. Firmware downloaded by the tool is the
property of its vendor and is not part of this repository.
