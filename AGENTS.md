# AGENTS.md - instructions for AI agents and automation

This file is the complete contract for driving `redmi-flasher` without reading the source. It is written for
an agent that has no other context. A human can use the same commands.

**Target hardware:** Redmi 电脑音箱 / Redmi PC Speaker (Xiaomi), chip MV-Silicon BP10, USB audio device
`2717:5086`; its FlashBoot bootloader is USB `0000:2244`. Windows 10/11 only.

---

## 1. Rules you must not break

1. **Use the CLI only, with `--json`.** Do not click or screenshot the GUI, do not automate Zadig or any
   other vendor GUI. For a human user, point them to `RedmiSpeakerFlasher-GUI.exe`.
2. **Never touch any USB device other than `2717:5086` (interface MI_04 only) and `0000:2244`.** The tool
   already filters strictly; do not add commands that open other HID devices.
3. **Flashing interrupts audio for about 2 minutes** (the speaker reboots into the bootloader). If a human is
   using the speaker right now, ask before flashing. Never flash in a retry loop; one `flash` call per
   explicit intent, then inspect the result.
4. **Never write or erase FlashBoot.** The tool aborts before erasing anything if the bootloader asks for
   FlashBoot (`answer[11] == 0x55`). Do not work around that.
5. **Never add delays after erase commands** and do not modify `Timing` defaults (200 ms read timeout,
   `n*2`/`n*3` ms erase wait, 3.5 s pause only after Code). Extra silence triggers the bootloader watchdog.
6. **Never flash an unverified firmware.** Only `--firmware noremind|remind` (official Xiaomi archive,
   SHA-256 checked) or a local `--file` the user explicitly gave you. Do not commit or redistribute `.mvax`,
   `.exe`, `.zip`, `.docx` files.
7. **Do not run `diag --jump`, `flash`, or `restore-voice` when the user said not to disturb the speaker.**
   `detect`, `fw-info` and `rename --dry-run` are passive and always safe.

---

## 2. Locating the executable

Any one of:

* `redmi-flasher` on `PATH` (installed via `pip install -e .` or `pipx install .`; entry point
  `redmi_flasher.cli:main`),
* `python -m redmi_flasher` from a source checkout (`src/` on `PYTHONPATH` or package installed),
* `RedmiSpeakerFlasher-CLI.exe` from the GitHub release zip, next to the GUI `RedmiSpeakerFlasher-GUI.exe`.

All examples below use `redmi-flasher`. On Windows PowerShell, check `$LASTEXITCODE` after each call.

Global flags, accepted **before or after** the subcommand:

| Flag | Meaning |
|---|---|
| `--json` | machine-readable stream on stdout (one JSON object per line) |
| `--lang en\|ru` | message language; default comes from the Windows UI language, override with `REDMI_FLASHER_LANG` |
| `--version` | print version and exit 0 |

Environment variables:

| Variable | Meaning |
|---|---|
| `REDMI_FLASHER_DATA_DIR` | move cache/logs/state here (default `%LOCALAPPDATA%\redmi-speaker-flasher`) |
| `REDMI_FLASHER_LANG` | `en` or `ru`, overrides the Windows UI language |
| `REDMI_TEST_FIRMWARE_DIR` | tests only: folder with a local `official.zip` for the opt-in real-archive test |

---

## 3. Output contract with `--json`

* **stdout** carries only JSON lines (UTF-8, one object per line, no pretty-printing, no extra text).
* **stderr** carries the same human-readable log lines (and `ERROR: ...` on failure); it may contain text.
* A log file with every message and every USB packet is written to `%LOCALAPPDATA%\redmi-speaker-flasher\logs\<command>_<YYYYMMDD_HHMMSS>.log`
  (or under `REDMI_FLASHER_DATA_DIR`). The path is in the `log` field of the result object.

`detect` with `--json` prints **exactly one flat JSON object** on stdout (no `event` wrapper, no log events
on stdout). All other commands print a stream of events:

```json
{"event": "log", "message": "Sending the flash plan (cxxx)..."}
{"event": "progress", "percent": 25.0, "text": "Code: block 1/2"}
{"event": "result", "command": "flash", "ok": true, "...": "..."}
{"event": "error", "exit_code": 2, "error_type": "DeviceNotFound", "message": "..."}
```

* Event order: zero or more `log`, zero or more `progress`, then either one `result` (success or partial
  result) or one `error` (failure), never both for the same failure.
  Exception: `flash` can emit a `result` with `"ok": false, "started": false` and then an `error` event
  with `"exit_code": 6` (firmware written, speaker needs a USB replug). Always treat the last line and the
  process exit code as authoritative.
* Unknown fields may be added; ignore them. Never parse the human-readable log.

### Exit codes (same in JSON mode as the process exit code)

| Code | Meaning | What the agent does next |
|---|---|---|
| exit 0 | success (`detect` always exits 0, even when the speaker is absent - inspect `state`) | done |
| exit 1 | other error: usage, protocol error (`ProtocolError`), FlashBoot protection (`FlashBootProtected`), stopped by user, unexpected exception (traceback is in the log file) | read `error_type`/`message`; if usage error, fix the command; do not blindly retry protocol errors |
| exit 2 | speaker not found: absent, or `diag` without `--jump` while the speaker is in audio mode | ask the user to connect the speaker with a USB **data** cable, `detect` again; or add `--jump` to `diag` with the user's consent |
| exit 3 | driver or access problem: `0000:2244` is bound to a driver other than HidUsb/WinUSB, or Windows denied the registry key for `rename` | show the user `message` (remove the third-party driver for `0000:2244` in Device Manager with "remove driver", replug); do not install drivers yourself |
| exit 4 | firmware file error: not MVAX, CRC mismatch, SHA-256 mismatch, download failed, archive has no matching file | check `--file`/`--firmware`; a SHA-256 mismatch on download means the official archive changed - stop and tell the user |
| exit 5 | speaker disappeared from USB while writing (unplugged, port reset) | nothing is bricked; connect the speaker again if needed and run `flash` once more |
| exit 6 | firmware written and confirmed, but the speaker did not appear as `2717:5086` within 30 s | ask the user to unplug and replug the USB cable, then run `detect`; do **not** flash again to "make it start" |

Code map in the source (`errors.py`): `FlasherError/ProtocolError/Stopped` 1, `DeviceNotFound` 2,
`DriverProblem` 3, `FirmwareError` 4, `DeviceLost` 5, `DeviceDidNotStart` 6.

---

## 4. Commands

### `detect`

```powershell
redmi-flasher detect --json
```

Passive. Never sends USB traffic to the speaker. stdout (flat object):

```json
{"state": "app", "vid": 6941, "pid": 20582, "usb_id": "2717:5086", "instance": "USB\\VID_2717&PID_5086\\20190808", "serial": "20190808", "usb_path": "\\\\?\\usb#...", "driver": "usbccgp", "hid_vendor_path": "\\\\?\\hid#vid_2717&pid_5086&mi_04#...", "ok": true, "tool": "redmi-flasher", "version": "1.0.0", "log": "C:\\...\\logs\\detect_....log"}
```

`state` values:

| `state` | Extra fields | Meaning |
|---|---|---|
| `app` | `instance`, `serial`, `usb_path`, `driver`, `hid_vendor_path` | audio mode, ready for `flash`, `restore-voice`, `diag --jump`, `rename` |
| `bootloader` | `driver` (`HidUsb`/`WinUSB`/other), `transport` (`hid`/`winusb`/`null`), `path`, `instance`, `usb_path`, `hid_path` | bootloader mode; `transport: null` means unsupported driver → exit 3 if you try to flash |
| `absent` | all fields `null` | not connected |

### `fw-info`

```powershell
redmi-flasher fw-info --file C:\path\firmware.mvax --json
redmi-flasher fw-info --firmware noremind --json     # or --firmware remind; default noremind
```

Validates the firmware (downloads the official archive if needed), never touches the speaker. Result fields:
`firmware` (`"file"|"noremind"|"remind"`), `path`, `sha256`, `size`, `crc16`, `flashboot_len`, `app_off`,
`app_bytes`, `const_bytes`, `const_addr`, `encrypted`, `code_blocks`, `const_blocks`, `info_packet` (hex of
the 256-byte plan packet), `log`. Exit 4 on any firmware problem. Useful to pre-check a file before flashing.

### `diag`

```powershell
redmi-flasher diag --json                # bootloader must already be present
redmi-flasher diag --jump --json         # if in audio mode, jump into the bootloader first (interrupts audio!)
redmi-flasher diag --file C:\fw.mvax --json
```

Read-only diagnostics of the bootloader: optional interrupt-IN probes, sends the plan packet (`cxxx`) built
from the chosen firmware (`--firmware noremind|remind`, default `noremind`, or `--file`), reads the answer and
reports what the bootloader asks to write. **Nothing is erased or written.** It is the safe way to check the
HID transport, the answer channel and the FlashBoot flag.

* In `app` state without `--jump` → exit 2, `err.no_bootloader_for_diag` (message tells you to use `--jump`).
* Result: `command: "diag"`, `ok`, `state: "bootloader"`, `firmware`, `sha256`, `transport`, `channel`
  (`"ctl"`, `"int"` or `"control"`), `plan_ok: true`, `plan_answer` (first 16 bytes hex), `flags`
  (e.g. `"55 55 ff ff"`), `need` (e.g. `["Code", "Const"]`), `would_write_flashboot` (must be `false`), `log`.
* No answer to the plan → exit 1 (`ProtocolError`).
* The bootloader returns to audio mode on its own if left idle; that is harmless.

### `flash`

```powershell
redmi-flasher flash --firmware noremind --json      # official, without startup voice
redmi-flasher flash --firmware remind --json        # official, factory startup voice
redmi-flasher flash --file C:\path\firmware.mvax --json
```

Exactly one of `--firmware noremind|remind` or `--file <path>` is required (missing/both → usage error,
process exits 2 via argparse before any JSON is printed). Optional `--no-jump`: do not send the jump command;
use only when the speaker is **already** in `0000:2244` (otherwise exit 2).

What happens: resolve/verify firmware → prepare bootloader (jump from `2717:5086` if needed; wait for
`0000:2244`; open HidUsb or WinUSB) → plan → write Code (~76 s) → 3.5 s pause, reopen, replan → write Const
(~22 s) → `upinfo` → wait up to 30 s for `2717:5086`. Typical duration 1 min 45 s plus download on the first
run (~15 MB). Timeout for the whole command: allow at least 5 minutes.

Progress events: `percent` 0..100 and `text` like `"Code: block 100/222"`, then `"checking the speaker"`.
Result (success):

```json
{"event": "result", "command": "flash", "ok": true, "firmware": "noremind", "path": "C:\\...\\noremind.mvax", "sha256": "06f8...9329", "started": true, "state": "app", "instance": "USB\\VID_2717&PID_5086\\20190808", "parts": ["Code", "Const"], "blocks_written": 277, "unconfirmed": 0, "seconds": 103.4, "total_seconds": 105.1, "log": "C:\\...\\logs\\flash_....log"}
```

`firmware` is `"file"` for `--file`; `path` is absolute; `parts` lists the parts fully written and
confirmed; `unconfirmed` counts blocks the bootloader did not confirm (0 on success).

Exit 6 case: a `result` event with `"ok": false, "started": false, "state": "bootloader"` (or `"absent"`)
is followed by `{"event": "error", "exit_code": 6, "error_type": "DeviceDidNotStart", "message": "..."}`.
Firmware is written; the user must replug the USB cable.

### `restore-voice`

```powershell
redmi-flasher restore-voice --json          # identical to: flash --firmware remind
```

Same events/result as `flash` (with `"command": "flash"`, `"firmware": "remind"`). Accepts `--no-jump`.

### `rename`

```powershell
redmi-flasher rename --name "Redmi Speaker" --json
redmi-flasher rename --name "Desk Speaker" --dry-run --json
redmi-flasher rename --name "Desk Speaker" --keyword "Redmi" --json
```

Changes how Windows displays the speaker (registry, no admin rights, audio mode only - the tool only edits
the registry, so it works regardless of USB state). Finds all audio endpoints (`Render` and `Capture`) whose
display name contains `--keyword` (default `Redmi`) or that were renamed earlier by this tool.

* Result: `command: "rename"`, `ok: true`, `dry_run`, `name` (trimmed, 1..63 chars), `endpoints` (list of
  `{side, guid, old, new, changed}`), `log`.
* `--dry-run` logs what would change and writes nothing.
* No endpoint found → exit 2 (`err.rename_no_target`). Access denied → exit 3 (`err.rename_access`).
* Empty or >63 character name → exit 1 (`FlasherError`, message says so); Python `argparse` errors (missing
  `--name`) exit 2 without JSON.
* The new name appears after the speaker reconnects (unplug/replug). It does not change the firmware's USB
  descriptor name "Redmi 电脑音箱".

---

## 5. Recommended pipelines

### 5.1 Check state only (always safe)

```
redmi-flasher detect --json     -> parse the single JSON line
```

### 5.2 Flash to "no startup voice" (user agreed, speaker free)

1. `redmi-flasher detect --json`
   * `absent` → ask the user to connect the speaker with a USB data cable; repeat.
   * `bootloader` with `transport: null` → report exit-3 instructions from `err.bootloader_driver`; stop.
   * `app` or `bootloader` with `transport: hid|winusb` → continue.
2. Optional pre-check: `redmi-flasher fw-info --firmware noremind --json` (downloads ~15 MB, exit 0 expected).
3. `redmi-flasher flash --firmware noremind --json` (timeout ≥ 5 min). Show progress to the user.
4. On exit 0: report success; the speaker is back in audio mode (`state: "app"`).
5. On exit 6: firmware is written. Ask the user to unplug and replug the USB cable, then `detect --json`
   and confirm `state: "app"`.
6. On exit 5: ask the user to check the cable / port, then `detect`; if the speaker is in `0000:2244` (or
   `app`), one more `flash` is enough.
7. On exit 2/3/4/1: follow the table in section 3; do not loop.

### 5.3 Restore the factory startup voice

`redmi-flasher restore-voice --json` (same steps as 5.2; firmware `remind`).

### 5.4 Rename the speaker in Windows

1. `redmi-flasher detect --json`; if `state == "bootloader"`, ask the user to replug so it returns to audio
   mode (renaming is a display-name operation, it is harmless, but the GUI only offers it in audio mode).
2. `redmi-flasher rename --name "<new name>" --dry-run --json` to show what would change.
3. `redmi-flasher rename --name "<new name>" --json`; ask the user to replug the USB cable to see the new name.

### 5.5 Diagnostics when a flash fails

* `redmi-flasher diag --jump --json` (only with the user's consent: it interrupts audio) or `diag --json`
  if the speaker is already in the bootloader. Never writes flash. Check `transport`, `channel`, `need`,
  `would_write_flashboot: false`.
* Read the log path from the result or error; packet-level details are in `%LOCALAPPDATA%\redmi-speaker-flasher\logs\`.

---

## 6. Error types and messages

`error_type` is the Python exception class name: `DeviceNotFound`, `DriverProblem`, `FirmwareError`,
`DeviceLost`, `DeviceDidNotStart`, `ProtocolError`, `FlashBootProtected`, `Stopped`, `FlasherError`.
`message` is already localized (`--lang`/`REDMI_FLASHER_LANG`/Windows language) and contains the concrete
hint (e.g. how to remove a foreign driver, "replug the USB cable"). Show it to the user as is; do not
translate or invent device paths yourself. Log/result messages use English or Russian per `--lang`.

If a usage error occurs (bad flags, missing required `--firmware`/`--file`/`--name`, unknown command),
`argparse` prints usage to stderr and exits 2 without any JSON. Check the command before running it.

---

## 7. Repository map for maintainers

```
src/redmi_flasher/
  cli.py             argparse, JSON event stream, exit codes
  gui.py             Tkinter one-window GUI (RedmiSpeakerFlasher-GUI.exe)
  theme.py           Astryx-inspired light/dark colour and spacing tokens for the GUI
  session.py         shared high-level flow: prepare bootloader, choose transport, flash, diagnose
  bootjump.py        2717:5086 -> 0000:2244 feature report
  usb_enum.py        SetupAPI enumeration, strict VID/PID filter, transport choice
  transport_hid.py   HidUsb transport (IOCTL_HID_SET_OUTPUT_REPORT / IOCTL_HID_GET_INPUT_REPORT overlapped)
  transport_winusb.py WinUSB transport (control transfers)
  protocol.py        FlashBoot protocol, Timing, Flasher, diagnose
  mvax.py            MVAX parser, CRC16/XMODEM, info_packet
  firmware_fetch.py  official archive download, SHA-256, extraction, cache
  rename.py          Windows audio endpoint registry rename
  i18n.py            EN/RU catalogue (key parity is tested)
  logbook.py, paths.py, errors.py, winerr.py
tests/               pytest (offline, mock transports) + fixture excerpt of the real successful flash log
docs/protocol.md     full wire protocol, timing rules, firmware format, verification status
docs/reverse-engineering.md   how the jump command and protocol were recovered, tooling
tools/re/            mvdis.py, hidproxy/ (research only; no vendor binaries in the repo)
packaging/           PyInstaller launchers, build.ps1, check_no_proprietary.ps1
.github/workflows/   CI: pytest, build exes, release on v* tags
```

Development rules:

* Python 3.9+, standard library only at runtime (`ctypes`, `tkinter`, `winreg`, `urllib`, `zipfile`);
  `pytest` is the only dev dependency, `pyinstaller` only for packaging. Windows-only runtime modules use
  `ctypes.WinDLL` at import time, so run tests on Windows.
* `python -m pytest -q` must stay green offline. Hardware tests are never part of the default suite; the
  opt-in real-firmware test is enabled with `REDMI_TEST_FIRMWARE_DIR`.
* Timing constants in `protocol.Timing` and the `erase_margin_ms = 0` rule are safety-critical (see
  `docs/protocol.md`).
* Never commit `.mvax`, `.exe`, `.zip`, `.docx`, `.dll`; run `packaging/check_no_proprietary.ps1`.
* After changing CLI behavior or JSON fields, update this file, `README.md`, `README.ru.md` and the tests.
