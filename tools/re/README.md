# Reverse-engineering tools

These tools are **not** needed to flash the speaker. They document how the protocol was recovered and let
you repeat the analysis on your own copy of the official vendor tool. No vendor binaries live in this
repository.

```
tools/re/
  mvdis.py              annotated x86 disassembler for pc_upgrade.exe (Capstone + pefile)
  hidproxy/hidproxy.c   proxy hid.dll that logs and forwards HidD_* calls
  hidproxy/hid.def      exports for the proxy DLL (x86)
  hidproxy/hidproxy.ini.example
```

## mvdis.py

Requirements: Python 3.9+, `pip install pefile capstone`.

`mvdis.py` expects a copy of the 32-bit vendor tool named `re_pc_upgrade.exe` in the current directory
(it is hard-coded in the script; that is the name used during the analysis). Copy it from the official
`烧录软件\PC端程序升级工具-*.zip` and pass the start and end virtual addresses in hex:

```powershell
python tools/re/mvdis.py 0x403f82 0x404200
```

The disassembler annotates calls and operands that point to imports (`HidD_SetFeature`, `HidD_SetOutputReport`,
…) and to printable strings. Key addresses and what they mean are listed in
[../../docs/reverse-engineering.md](../../docs/reverse-engineering.md).

## hidproxy

`hidproxy` is a drop-in `hid.dll` for the vendor tool's folder: Windows loads the proxy first, the proxy
loads the real `%SystemRoot%\System32\hid.dll`, logs every `HidD_*` call into `hidproxy.log` **next to the
DLL**, and forwards it. The log path is resolved at runtime from the DLL location, so the vendor tool can be
started from any working directory.

Build (x86, because `pc_upgrade.exe` is 32-bit). From an **x86 Native Tools** command prompt:

```
cl /nologo /LD /O2 hidproxy.c /link /DEF:hid.def /OUT:hid.dll
```

Copy `hid.dll` and a `hidproxy.ini` (start from `hidproxy.ini.example`) next to the vendor tool's
`pc_upgrade.exe` in a scratch copy of the tool folder, not in the original archive. With `Passthrough=1`
the proxy only logs. Launch the vendor tool once with the speaker in audio mode (`2717:5086`) and start an
upgrade to capture the first packet sent to MI_04. The log contains lines for the jump command and its
feature reply.

Options in `hidproxy.ini` (`[proxy]` section):

| Key | Default | Meaning |
|---|---|---|
| `Passthrough` | `0` | `1` = log and forward only. `0` = for bootloader handles (`vid_0000&pid_2244`) also apply the research workarounds: swallow GET_REPORT timeouts, read the already-filled buffer, and hold the bus for `PostEraseCmdDelayMs` after erase commands |
| `PostEraseCmdDelayMs` | `3000` | passthrough=0 only: delay after `codedata`/`constdat` (research; the production flasher uses no such delay) |
| `MaxTimeoutRetries` | `6` | passthrough=0 only: retries when a bootloader read times out |
| `RetryDelayMs` | `200` | passthrough=0 only: delay between those retries |

Safety notes:

* The production flasher does not use this proxy and does not talk to handles other than `0000:2244`.
* **Remove `hid.dll`, `hidproxy.ini` and `hidproxy.log` from the vendor tool's folder when you are done.**
  Leaving the proxy there changes how the vendor tool behaves (especially with `Passthrough=0`).
* Do not put the proxy into a system directory or overwrite the real `hid.dll` in `System32`.
* Only run experiments on hardware you own; never flash anything except the official firmware for this
  speaker model.
