# Redmi PC Speaker (Redmi 电脑音箱): USB protocol, firmware format and flash procedure

This document describes everything the flasher does on the wire. It is the reference for
`src/redmi_flasher/` and the evidence behind every timing constant. All facts below were obtained by
reverse-engineering the official vendor tool and confirmed on a real speaker (December 2026), except where a
paragraph explicitly says "not verified on hardware yet".

> Unofficial documentation. No Xiaomi or MV-Silicon binary, archive or firmware image is distributed in this
> repository; the flasher downloads the official archive from Xiaomi and checks its SHA-256.

---

## 1. Device

| Item | Value |
|---|---|
| Model | Redmi 电脑音箱 (Xiaomi Redmi PC Speaker), USB and Bluetooth (BT983) |
| USB chip | MV-Silicon (山景) BP10, firmware container magic `MV\xB1\x58` ("MVAX") |
| Audio mode | USB `2717:5086`, composite device |
| Bootloader mode (FlashBoot) | USB `0000:2244`, single HID interface |

Audio mode (`2717:5086`) interfaces:

| Interface | Class | Purpose |
|---|---|---|
| MI_00 | Audio (MEDIA) | USB speakers; Windows shows it as "Redmi 电脑音箱" |
| MI_03 | HID consumer control | media keys; input reports only |
| MI_04 | HID vendor-defined, usage page `0xFF00`, usage `0x55AA` | receives the "jump to bootloader" feature report |

The serial number in audio mode is `20190808`
(`USB\VID_2717&PID_5086\20190808`), so the device instance is stable across replugs.

Bootloader mode (`0000:2244`):

* one HID interface, usage page `0xFF00`, usage `0xAA55`;
* input report 257 bytes, output report 257 bytes, feature report 9 bytes
  (caps reported as 257/257/9: report ID byte `00` + 256 bytes of payload);
* on a clean Windows install HidUsb binds to it automatically; if WinUSB was installed with Zadig, the
  flasher still works through WinUSB.

The flasher never opens any USB device other than `2717:5086` (interface MI_04 only) and `0000:2244`.

---

## 2. Entering the bootloader from audio mode

The vendor tool (`pc_upgrade.exe`) sends a HID **feature report** to the vendor interface MI_04 of
`2717:5086`:

```
HidD_SetFeature(handle, { 00 AA 00 00 00 00 00 00 00 }, 9)
```

The speaker answers; reading the feature report back with `HidD_GetFeature` returns

```
EE 55 01 00 03 04 00 08 00
```

Byte 1 (`0x55`) is the acknowledgement. After that the speaker disconnects and re-enumerates as `0000:2244`
within about 3.3 s (observed 2.5–4 s; the flasher waits up to 10 s).

Notes:

* The handle is opened with `CreateFileW(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, ..., OPEN_EXISTING, 0, 0)`;
  in `bootjump.py` the path comes from the HID interface of `2717:5086` with `mi=4`, e.g.
  `\\?\hid#vid_2717&pid_5086&mi_04#...#{4d1e55b2-f16f-11cf-88cb-001111000030}`.
* The bootloader does **not** wait forever: with no USB traffic it returns to audio mode by itself after a
  short idle period. This is why a plain jump-and-wait does not work: the flasher starts the protocol in the
  same breath (see `session.prepare_bootloader()` and the `log.jump_idle_hint` message).
* `bootjump.py` sends the report with `HidD_SetFeature` on a non-overlapped handle opened with
  `GENERIC_READ | GENERIC_WRITE`; `HidD_GetFeature` reads the 9-byte answer.

How this was found and how to reproduce it is described in [reverse-engineering.md](reverse-engineering.md).

---

## 3. Bootloader HID report protocol

All packets are **256 data bytes**. A HID report is 257 bytes on the wire: report ID `00` followed by the
256-byte payload. The device prefixes some input reports with the report ID and some responses are read
through the control pipe without it; `HidTransport._normalize()` accepts both layouts (see below).

### 3.1 Transports

| Driver bound to `0000:2244` | Transport | How reports are moved |
|---|---|---|
| `HidUsb` (default, no admin) | `transport_hid.HidTransport` | output: `DeviceIoControl(IOCTL_HID_SET_OUTPUT_REPORT)` overlapped; input: `DeviceIoControl(IOCTL_HID_GET_INPUT_REPORT)` overlapped, fallback `ReadFile` (interrupt IN) |
| `WinUSB` (e.g. after Zadig) | `transport_winusb.WinUsbTransport` | raw control transfers `SET_REPORT`/`GET_REPORT` plus an interrupt IN pipe probe |
| anything else | unsupported → exit code 3 with instructions | — |

HID constants (from the Windows SDK `hidclass.h`, verified by computing `CTL_CODE(FILE_DEVICE_KEYBOARD=0x0B, function, method, FILE_ANY_ACCESS)`):

| Request | Definition | Value |
|---|---|---|
| `IOCTL_HID_SET_OUTPUT_REPORT` | `HID_IN_CTL_CODE(101)` (METHOD_IN_DIRECT = 1) | `0x000B0195` |
| `IOCTL_HID_GET_INPUT_REPORT` | `HID_OUT_CTL_CODE(104)` (METHOD_OUT_DIRECT = 2) | `0x000B01A2` |

WinUSB control transfers (same requests the HID class driver issues):

```
SET_REPORT output: bmRequestType 0x21, bRequest 0x09, wValue 0x0200, wIndex interface, 256 bytes
GET_REPORT input : bmRequestType 0xA1, bRequest 0x01, wValue 0x0100, wIndex interface, 256 bytes
```

### 3.2 Bug #1: GET_REPORT never completes its status stage

The bootloader puts the 256 answer bytes into the input buffer immediately, but the transaction never
completes: `GetOverlappedResult`/`WinUsb_ControlTransfer` ends with `ERROR_SEM_TIMEOUT` (121) or
`ERROR_OPERATION_ABORTED` (995, after cancel) and reports `n = 0` transferred bytes.

Workaround used by both transports:

1. Fill the 256-byte input buffer with `0xEE` before the read.
2. Issue the read as an overlapped request with a **200 ms** timeout.
3. Cancel it with `CancelIoEx` when the timeout expires.
4. If the buffer differs from the `0xEE` fill pattern (or `ok` is true, or `n >= 256`), the answer is there:
   use the buffer even though the API returned an error. A `0xEE` buffer means "no answer yet".

`HidTransport._normalize()` turns the 257-byte HID buffer into a 256-byte payload:

* if `raw[:4] == b"cxxx"` the payload starts at offset 0 (layout without a report ID byte);
* otherwise the payload is `raw[1:257]` (report ID at `raw[0]`).

The HID transport remembers which input channel delivered data (`ctl` = `IOCTL_HID_GET_INPUT_REPORT`,
`int` = `ReadFile` interrupt IN) and tries that channel first next time. The first probe of the other
channel costs at most one short timeout.

### 3.3 Bug #2: watchdog reboot after an erase command

If the USB bus stays silent for roughly one second after `codedata` or `constdat`, the bootloader reboots
itself and re-enumerates (the host sees `ERROR_DEVICE_NOT_CONNECTED` 1167). The vendor tool issues
`GET_REPORT` with a ~5 s timeout after every packet of a block, so on some PCs the speaker drops off the bus
in the middle of a flash ("stops at 60% and falls back to 0%"). Delays "for safety" after erase make it
worse, not better.

Hard rules followed by `protocol.Timing` and `protocol.Flasher`:

* the silence after the erase command is exactly the formula below plus `erase_margin_ms`, which is **0**;
* there is **no** pause longer than ~0.5 s between the erase command and the last block of that part;
* every answer read is bounded by 200 ms; the 500 ms retry is only used when the 200 ms read saw nothing at
  all (buffer still all `0xEE`), and it is still far below the ~1 s watchdog;
* the only long silence is the 3.5 s pause **after** a part is fully written and confirmed (after Code).

### 3.4 Timing constants

| Constant | Value | Notes |
|---|---|---|
| `resp_timeout_ms` | 200 ms | bug #1 |
| `resp_retry_timeout_ms` | 500 ms | second read only if the first saw no data at all |
| `set_report_timeout_ms` | 5000 ms | |
| `send_retries` / `send_retry_delay_s` | 8 / 0.2 s | only for retryable errors such as STALL (31) |
| `pkt_delay_code_s` | 1 ms between packets | |
| `pkt_delay_const_s` | 5 ms between packets | |
| `code_pause_ms` | 3500 ms | after Code is written and confirmed |
| `final_pause_ms` | 100 ms | before `upinfo` |
| `reopen_wait_s` | 25 s | waiting for the bootloader after the pause |
| `boot_wait_s` | 30 s | waiting for audio mode after `upinfo` |
| `max_bad_blocks` | 3 consecutive | stop if the bootloader rejects 3 blocks in a row |
| `erase_margin_ms` | 0 | **do not increase** |

Erase wait, where `n` is the number of 4 KiB blocks (`ceil(len / 4096)`):

| Part | n ≤ 499 | n > 499 | Official firmware | Observed |
|---|---|---|---|---|
| Code | `n * 2` ms | `n * 3` ms | 222 blocks → **444 ms** | block 1 sent 509 ms after erase cmd |
| Const | `n * 3` ms | `n * 8` ms | 55 blocks → **165 ms** | first packet took 227 ms on hardware, next block ok |

The observed numbers are in `tests/fixtures/flash_success_excerpt.log`; `tests/test_fixture.py` asserts the
formulas against that log.

---

## 4. Flash protocol

One full flash takes about 1 min 45 s on hardware (Code 222 blocks ≈ 76 s, Const 55 blocks ≈ 22 s, plus
pauses, erase and boot wait). Every step is logged, and with `--json` every step is a JSON event.

### 4.1 Plan (`cxxx`)

Host → device: 256-byte packet starting with ASCII `cxxx`; device → host: 256-byte answer starting with
`cxxx` (probe with the first 16 bytes shown):

```
63 78 78 78 00 00 00 00 55 55 ff ff ff 70 03 00
c x x x                        ^^ ^^ ^^ ^^
answer[8]  = 0x55  -> write Code
answer[9]  = 0x55  -> write Const
answer[10] = 0x55  -> write Config   (never requested for this speaker)
answer[11] = 0x55  -> write FlashBoot
```

`ff` means "do not write". For the Redmi PC Speaker the answer is `55 55 ff ff` (Code and Const).
If `answer[11] == 0x55`, the flasher aborts **before erasing anything** (`FlashBootProtected`, exit code 1).
This is checked again after the post-Code replan; Const is not erased in that case either.

Plan packet layout built by `Firmware.info_packet()`:

| Offset | Size | Value |
|---|---|---|
| `0x00` | 4 | `"cxxx"` |
| `0x04` | 4 | `00 00 00 00` |
| `0x08` | 4 | length of application code (Code payload after FlashBoot) |
| `0x0C` | 4 | length of Const |
| `0x10` | 4 | Const flash address (`0x1c7000`) |
| `0x14` | 1 | `0x55` if the code is encrypted (`code[0xFF] == 0x55`), else `0xFF` |
| `0x18` | 4 | `app[0xB8:0xBC]` (bytes from the application header) |
| `0x1C` | 1 | `0x6E` |
| `0x20` | 4 | FlashBoot length (`u24 code[0xE0]`, normally `0x12620`) |
| `0x24` | 4 | `code[0xBC:0xC0]` |
| `0x30` | 4 | `code[0xCC:0xD0]` |
| `0x34` | 1 | `0x02` (Code package id) |
| `0x35` | 1 | `0x04` (Const package id) if Const is present, else `0x00` |
| `0x38` | 3 | `03 02 00` (config / header marker as in the vendor tool) |
| `0x3B` | 197 | zero |

For the official `noremind.mvax` the first 0x20 bytes are
`63 78 78 78 00 00 00 00 c8 d0 0d 00 00 70 03 00 00 70 1c 00 55 00 00 00 29 87 d8 e3 6e 00 00 00 20 26 01 00`
(`0xdd0c8` code bytes, `0x37000` const bytes at `0x1c7000`). The packet matches the vendor tool byte for
byte (fields `0x24`–`0x2F` depend on the firmware image).

### 4.2 Writing one part

Given `data` (application code or Const image) of `n = ceil(len(data) / 4096)` blocks:

1. Pad `data` with zeros to `n * 4096` bytes.
2. Send the erase command (one 256-byte report):
   * Code: `"codedata"` + 248 zero bytes;
   * Const: `"constdat"` + `u32 len(data)` at offset 8 + `u32 flash_address` at offset 12 + zeros.
3. Wait in silence exactly `erase_ms` (table in §3.4). No USB traffic during the wait; the flasher only
   polls Windows device presence through SetupAPI (no bus traffic) to notice if the device vanishes.
4. Send the blocks **in the order 1, 2, …, n−1, 0** (block 0 last; the vendor tool does the same).
   Each block is 16 packets of 256 bytes = 4096 bytes. The first block is followed by a GET_REPORT read.
5. After each block, read one answer (within the 200 ms / 500 ms timeouts). The bootloader echoes the
   block's first packet with byte 8 replaced by `0x55`; `answer[8] == 0x55` confirms the block was written.
   Any other answer or no answer counts as "unconfirmed":
   * the flasher logs the block, keeps going and remembers the count;
   * 3 consecutive unconfirmed blocks abort the flash (`ProtocolError`, exit code 1);
   * if the part completes with unconfirmed blocks, it is not accepted as written (`err.unconfirmed`).

The order is intentional: the bootloader validates/commits block 0 last, so a part is only "activated" when
all other blocks are in place.

### 4.3 Full sequence

```
open transport (fresh)
plan  cxxx                         -> 55 55 ff ff          (abort if answer[11] == 55)
[Code]  codedata, wait 444 ms, blocks 1..221, 0 (16 packets + answer each)
        pause 3500 ms in silence
        close transport
        wait for 0000:2244 to re-enumerate (up to 25 s) and open a fresh transport
        plan  cxxx                 -> 55 55 ff ff          (abort if answer[11] == 55)
[Const] constdat len addr, wait 165 ms, blocks 1..54, 0 (16 packets + answer each)
        pause 100 ms
        send upinfo (byte 0..5 = "upinfo", bytes 8..9 = "ok"); do not read an answer
        STALL (31) / BAD_COMMAND (22) / device gone here are normal: the speaker is rebooting
wait up to 30 s for 2717:5086 to appear (find_app)
        if it does not appear: exit code 6, ask for a USB replug
```

The post-Code replan normally answers `55 55 ff ff` again; the flasher writes Const because
`answer[9] == 0x55`. If Const is absent from the firmware file, it is skipped. Config is never written by
this tool.

### 4.4 Speaker did not come back

On the first hardware flash with the vendor-compatible timing the speaker did not re-enumerate after
`upinfo` until the USB cable was replugged (see the last lines of the fixture log: "did not appear within
30 s"). The firmware was written and confirmed by the bootloader; after the replug the speaker booted with
the new firmware. This is why `flash` waits 30 s and returns exit code 6 with a clear "replug the USB cable"
message instead of claiming failure or retrying automatically.

---

## 5. MVAX firmware container

All multi-byte integers are little-endian.

```
"MV\xB1\x58" | u8 package_count | package... | u16 CRC16 | 00 00

package := u8 id | u32 len | u32 obj | data[len - 4]
```

* `len` includes the 4 bytes of `obj`; data length is `len - 4`.
* The last four bytes are `CRC16/XMODEM` (poly `0x1021`, init 0, no reflection) of every byte before them,
  stored low byte first, followed by two zero bytes. Check value: `crc16_xmodem(b"123456789") == 0x31C3`.

Packages found in the official Redmi PC Speaker files:

| id | Meaning | Notes |
|---|---|---|
| 1 | info | 0x0f bytes, obj `0x69ba35` |
| 2 | **Code** | obj 0; starts with FlashBoot |
| 3 | config | 0x5f0 bytes, obj 0; not written by the flasher |
| 4 | **Const** | obj = flash address `0x1c7000`, 0x37000 bytes, data starts with `MVUB` |
| 6 | MVSKeyFile | 0x30 bytes |

Code package (id 2):

* `u24 code[0xE0]` = FlashBoot length (`0x12620` for the official builds);
* `code[0xFF] == 0x55` → encrypted image (decrypted on the chip while writing; the host streams it as is);
* application code starts at `app_off = align_up(flashboot_len, 0x10000)` = `0x20000`;
* the flasher writes `code[app_off:]` and **never** anything before `app_off`, so FlashBoot at address 0 is
  never erased or rewritten;
* the firmware must have non-empty application code after `app_off` (`err.fw_no_app`).

The two official firmwares differ only in the Code package; Const is identical. `noremind` has
`len(app) = 0xdd0c8` (222 blocks), `remind` has `0xdd088` (222 blocks as well). FlashBoot is `0x12620` bytes
in both.

### 5.1 Rename in Windows

The device name is a property of every Windows audio endpoint:

```
HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\{Render|Capture}\{endpoint-guid}\Properties
    {b3f8fa53-0004-438e-9003-51a46e139bfc},6   REG_SZ   Redmi 电脑音箱    <- device name
    {a45c254e-df1c-4efd-8020-67d146a850e0},2   REG_SZ   Speakers          <- endpoint description (untouched)
```

* No administrator rights are needed: `BUILTIN\Users` has `QueryValues, SetValue` on the `Properties` key.
* `reg add` and PowerShell's `Set-ItemProperty` request more access than needed and fail with "access
  denied" even for administrators. Opening the key with exactly
  `KEY_SET_VALUE | KEY_QUERY_VALUE` (`winreg.OpenKey(..., 0, KEY_SET_VALUE | KEY_QUERY_VALUE)`) works as a
  normal user.
* The new name is shown after the speaker reconnects (unplug/replug the USB cable) or after restarting the
  audio service (needs admin, the flasher does not do that).
* Endpoints renamed by the flasher are remembered by guid in `%LOCALAPPDATA%\redmi-speaker-flasher\renamed_endpoints.json`,
  so a second `rename` (or the GUI button) finds them even after the name no longer contains "Redmi".
* This changes only the Windows display name. The USB descriptor built into the encrypted firmware still
  says "Redmi 电脑音箱".

---

## 6. Official firmware

The flasher never ships firmware. It downloads the official Xiaomi archive:

```
https://ics-resources.xiaomi.com/ics-resources/others/668620d50fb9e85d4a50355f.zip
```

| Kind | File inside the archive (zip member names are UTF-8/GBK, matched by content hash) | SHA-256 | CRC16 | Size |
|---|---|---|---|---|
| archive | `668620d50fb9e85d4a50355f.zip` | `5f75afd640a36aff10b04824e9241c896bd57cdb47e9b23a223c2fdde15775b6` | — | 15 638 559 |
| `noremind` (no startup voice) | `YM_BT983(N_REMIND)_E08_20240628_V39_1048B2_0x7331.MVAX` | `06f8e6a1662f3c7c5940f1b2189067aa8ee8da6bc3668567d396e96afc7f9329` | `0x0141` | 1 263 405 |
| `remind` (factory startup voice) | `YM_BT983_E08_20240621_V39_1048B2_0xD4E2.MVAX` | `cc553a19c02095950409de509b0806be24351052a827090eece6ad7a086de7d3` | `0x2a88` | 1 263 341 |

Behaviour of `firmware_fetch.fetch()`:

1. If `<cache>/<kind>.mvax` exists and its SHA-256 matches → use it (no network).
2. If `<cache>/official.zip` exists and its SHA-256 matches the archive hash → reuse it.
3. Otherwise download to `official.zip.part` and rename it into place.
4. If the archive SHA-256 equals the known hash, log it. If Xiaomi replaced the archive (hash differs), log a
   warning and continue.
5. Open every `.MVAX` member in the archive, compute its SHA-256, and extract the one that matches the
   requested firmware hash. Member names are not trusted (they can be garbled by GBK/UTF-8 recoding).
6. Nothing matched → `FirmwareError` (exit code 4). An unverified firmware is never flashed.

Cache, logs and state live in `%LOCALAPPDATA%\redmi-speaker-flasher\` (`firmware\`, `logs\`,
`renamed_endpoints.json`). Override with `REDMI_FLASHER_DATA_DIR`.

---

## 7. Exit codes

| Code | Meaning | Typical cause |
|---|---|---|
| 0 | success | |
| 1 | other error | protocol error, FlashBoot protection, user interrupt, usage, unexpected exception |
| 2 | speaker not found | not connected, charge-only cable, bootloader not present (`diag` without `--jump` in audio mode) |
| 3 | driver / access problem | `0000:2244` bound to a driver other than HidUsb/WinUSB, registry access denied |
| 4 | firmware file error | not MVAX, CRC mismatch, SHA-256 mismatch, download failed, missing member in archive |
| 5 | speaker disappeared during writing | USB drop in the middle of a part (safe: run `flash` again) |
| 6 | firmware written, speaker did not start | did not re-enumerate as `2717:5086` within 30 s → replug the USB cable and `detect` |

In audio mode, `flash` first sends the jump report (unless `--no-jump`), waits for `0000:2244`, and starts
the protocol immediately. In bootloader mode it skips the jump. A speaker that is already in the bootloader
never goes back to audio mode until the protocol times out, which is harmless.

---

## 8. Recovery

The tool never erases or writes FlashBoot, and never writes Config. FlashBoot stays intact even if a flash
is interrupted at any point (USB unplugged, process killed, power loss on the host). In that case the
speaker stays in `0000:2244` (it may need a replug to show up again) and a new `flash` run simply repeats
the procedure. There is no known way to brick the speaker with this protocol as long as the FlashBoot flag
is respected – which the code enforces before any erase.

If the speaker stops enumerating as `2717:5086` while in audio mode, unplug and replug the USB cable (use a
rear port or a powered hub if the port is flaky) and run `detect`.

---

## 9. Verification status

| Item | Status |
|---|---|
| Entering the bootloader from `2717:5086` (feature report on MI_04) | verified on hardware, 2026-12-19 |
| WinUSB protocol (plan, erase, 222 + 55 blocks, `upinfo`, 30 s boot wait) | verified on hardware, 2026-12-19, with the original single-file script this code reproduces (`tests/fixtures/flash_success_excerpt.log`); the modular package replays the same bytes and is covered by the mock-transport tests |
| Bootjump → bootloader → protocol run in one process (new package) | **not yet re-run on hardware**; both halves were verified separately |
| HidUsb transport (default driver, no Zadig) | implemented, unit-tested (IOCTL constants, buffer normalisation, channel selection); **full flash over HidUsb is not yet verified on hardware** – the first full cycle was done over WinUSB. The protocol bytes are identical on both transports. |
| Rename in Windows registry | verified on hardware: persisted across replug |
| Official archive, SHA-256, extraction, 222 + 55 blocks, info packet bytes | verified against the real archive/firmwares offline (opt-in test, see below) |
| GUI | implemented; shares the same `session`/`protocol` code path as the CLI; not covered by automated UI tests |

The opt-in test against a local copy of the real files:

```powershell
$env:REDMI_TEST_FIRMWARE_DIR = "D:\redmi-assets"   # folder with official.zip (and optionally *.mvax)
python -m pytest -q tests/test_firmware_fetch.py
```
