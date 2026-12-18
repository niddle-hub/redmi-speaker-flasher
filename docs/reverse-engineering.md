# Reverse-engineering notes

How the pieces of [protocol.md](protocol.md) were found, and how to reproduce or extend the analysis. Nothing
in this repository contains Xiaomi or MV-Silicon binaries; the vendor tool, the official archive and the
firmware images stay outside the repository and outside git.

Ethics and scope: this was done for interoperability with hardware we own (switching off a startup sound
and restoring it). The tool only uses the official firmware published by Xiaomi for this model and does not
bypass any protection. FlashBoot is never modified.

---

## 1. What was analysed

* `pc_upgrade.exe` (32-bit PE, base `0x400000`, no ASLR), part of the official
  `烧录软件\PC端程序升级工具-20231226.zip` inside the Xiaomi archive. It contains the FlashBoot update
  protocol and the bootloader entry command.
* `PcTools.exe` (GUI front-end that launches `pc_upgrade.exe`).
* The official archive and its two `.MVAX` files (see protocol.md §6).
* A live speaker (`2717:5086`) and its bootloader (`0000:2244`).

The copies used during the analysis are kept outside the repository (for example in a separate folder next
to the checkout). `*.exe`, `*.mvax`, `*.zip`, `*.docx` are ignored by git and checked by
`packaging/check_no_proprietary.ps1`.

---

## 2. Entering the bootloader (the "jump" command)

### 2.1 Static analysis lead

Disassembly of `pc_upgrade.exe` (see `tools/re/mvdis.py`) gave the call chain:

| Address | Role |
|---|---|
| `0x4039f0` | device watcher: `0x402f00(0xaa)` looks for the audio-mode device ("SDK_USB"), `0x402f00(0x55)` looks for FlashBoot; enumerates HID devices through SetupAPI and compares VID/PID/usage |
| `0x403f82` | logs `"send chip reset CMD..."`, calls `0x401b90(0xaa)` (open the audio-mode device), then `0x402720` (`CreateFileW`), branches to `0x406537` (`"SDK_HID USB Linked.."`) or `0x406b36` (`"Jump to FlashBoot,NOT linked(status=0,timeout)...,%d"`) |
| `0x4027e0` | generic report sender: `al=8` → `HidD_SetOutputReport` with 0x101 bytes; `al=7` → **`HidD_SetFeature` with 9 bytes** |
| `0x405dd6` | builds the 9-byte feature report for the vendor interface MI_04 of `2717:5086` |

The buffer sent through `0x4027e0` with `al=7` is `00 AA 00 00 00 00 00 00 00`.

### 2.2 Dynamic confirmation

To be independent of the static reading, the vendor `hid.dll` calls were also intercepted with
`tools/re/hidproxy/` (a proxy `hid.dll` that logs and forwards `HidD_*` exports). With `Passthrough=1` placed
next to `pc_upgrade.exe`, the first packet addressed to `2717:5086` was:

```
HidD_SetFeature(handle, 00 AA 00 00 00 00 00 00 00, 9)
HidD_GetFeature(...) -> EE 55 01 00 03 04 00 08 00
```

(`EE` is the uninitialised/proxy fill byte; byte 1 = `0x55` is the chip-reset acknowledgement.)

After the command the speaker leaves the bus and re-enumerates as `0000:2244` after roughly 3.3 s. This is
implemented in `src/redmi_flasher/bootjump.py` and verified on hardware: `HidD_SetFeature` + `HidD_GetFeature`
returned `ee 55 01 00 03 04 00 08 00` and the bootloader appeared ~3.3 s later.

### 2.3 Why "jump and wait" is not enough

The bootloader returns to audio mode on its own when no USB traffic arrives for a short time (idle timeout).
So the tool sends the jump report, waits for `0000:2244` to appear (up to 10 s), opens it and starts the
flash plan immediately.

---

## 3. Protocol findings

The first working implementation used WinUSB on `0000:2244` (installed with Zadig) and produced the
successful flash log in `tests/fixtures/flash_success_excerpt.log`. The important discoveries:

1. **`GET_REPORT` always times out after the data arrived.** The answer bytes are in the buffer, the status
   stage never completes (`ERROR_SEM_TIMEOUT` 121). The fix is a 200 ms overlapped read and accepting the
   buffer when it differs from the `0xEE` fill pattern. The vendor tool waits ~5 s per read.
2. **Watchdog after erase.** After `codedata`/`constdat` about one second of bus silence makes the
   bootloader reboot and re-enumerate. The vendor tool's slow reads explain the notorious "flashing stops at
   N% and restarts from 0" reports. A test with an explicit "safety" pause of 2.5–3 s after erase made the
   failure earlier and reproducible, and a clean WinUSB test (without HidUsb polling) failed the same way,
   refuting the "HidUsb / AMD USB controller resets the port" theory. The Xiaomi warning about AMD systems
   is most likely a symptom of this bug.
3. **Timing that works** (and is enforced in `protocol.Timing`): erase wait `n*2` ms for Code (`n*3` if
   n > 499), `n*3` ms for Const (`n*8` if n > 499), no extra margin; 200 ms answer timeout, 500 ms retry only
   if no data at all; 3.5 s pause only after Code is fully confirmed, then replug-in-software (reopen) and a
   second plan; `upinfo/ok` at the end without waiting for an answer.
4. **Block order** is 1 … n−1, then 0, 16 packets of 256 bytes per block. Confirmation is the echo of the
   block's first packet with byte 8 set to `0x55`.
5. **Info packet** (`cxxx`) fields were reconstructed from the vendor tool and checked byte for byte against
   the real `noremind.mvax` (protocol.md §4.1). It contains the code and const lengths, the const address,
   the encryption flag, a few header bytes of the application and the FlashBoot length.
6. **After `upinfo`** the speaker may not re-enumerate until the USB cable is replugged; the first hardware
   flash ended exactly like that (30 s timeout, then replug, speaker started fine). Hence exit code 6.

Transport note: the bootloader speaks HID report protocol. The HID class driver's control requests are the
same as the WinUSB control transfers used in the verified run:

* `DeviceIoControl(IOCTL_HID_SET_OUTPUT_REPORT)` / `HidD_SetOutputReport` / `WriteFile` ↔
  `SET_REPORT` output (`0x21, 0x09, wValue 0x0200`);
* `DeviceIoControl(IOCTL_HID_GET_INPUT_REPORT)` / `ReadFile` ↔ `GET_REPORT` input (`0xA1, 0x01, wValue 0x0100`).

`IOCTL_HID_SET_OUTPUT_REPORT = 0x000B0195` (`HID_IN_CTL_CODE(101)`) and
`IOCTL_HID_GET_INPUT_REPORT = 0x000B01A2` (`HID_OUT_CTL_CODE(104)`) were recomputed from the formulas in
`hidclass.h` and asserted in `tests/test_transport.py`.

---

## 4. Driver situation

| Situation on `0000:2244` | What the flasher does |
|---|---|
| HidUsb (clean Windows default) | `transport_hid.HidTransport`, no driver installation, no admin rights |
| WinUSB (installed earlier with Zadig) | `transport_winusb.WinUsbTransport`, still works |
| any other driver (libusbK, custom INF, …) | reports exit code 3 and explains how to remove the driver in Device Manager; it does **not** install or replace drivers |

We deliberately do not ship or invoke Zadig, libwdi or a driver installer, and never automate GUI tools with
synthetic clicks or screenshots.

---

## 5. Tooling in `tools/re/`

### `mvdis.py`

A small Capstone-based disassembler with inline annotations for imports and strings of `pc_upgrade.exe`.
See `tools/re/README.md`.

### `hidproxy/`

A proxy `hid.dll` that forwards the `HidD_*` exports to the system DLL and logs every call. Used to capture
the jump command. See `tools/re/hidproxy/README.md` and `hidproxy.ini.example`.
**Always remove the proxy `hid.dll` from the vendor tool's folder after capturing** – leaving it there makes
the vendor tool use the proxy's research workarounds.

---

## 6. Key addresses in `pc_upgrade.exe`

| Address | Description |
|---|---|
| `0x4039f0` | device watcher (audio mode / bootloader detection) |
| `0x402f00` | device search by type (`0xaa` audio, `0x55` bootloader) |
| `0x403f82` | "send chip reset CMD..." path |
| `0x401b90` | open audio-mode device |
| `0x402720` | `CreateFileW` wrapper |
| `0x4027e0` | report sender: `SetOutputReport` (0x101 bytes) or `SetFeature` (9 bytes) |
| `0x405dd6` | builds the 9-byte jump feature report |
| `0x406537` / `0x406b36` | success / timeout log branches after the jump |
| `0x401f8f` | VID/PID regex (`VID_(\w+)&PID_(\w+)`) used during enumeration |
