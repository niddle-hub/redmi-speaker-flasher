# hidproxy - logging proxy for the vendor tool's `hid.dll` calls

`hidproxy.c` + `hid.def` build into a 32-bit `hid.dll` that forwards all `HidD_*` exports of the HID
library to the real system DLL, optionally applying the two protocol workarounds researched on this speaker.
It was used to confirm the "jump to bootloader" feature report captured by static analysis.

Full description, build instructions and safety notes: [../README.md](../README.md).

Quick start:

1. Copy the vendor tool folder (`pc_upgrade.exe`, `PcTools.exe`, its DLLs) into a scratch folder outside
   this repository.
2. Build the x86 DLL: `cl /nologo /LD /O2 hidproxy.c /link /DEF:hid.def /OUT:hid.dll`.
3. Copy `hid.dll` into the scratch folder, together with `hidproxy.ini` (copy `hidproxy.ini.example` and
   keep `Passthrough=1` for logging only).
4. Start the tool with the speaker in audio mode (`2717:5086`), begin an upgrade and read `hidproxy.log`
   (created next to `hid.dll`).
5. Delete `hid.dll`, `hidproxy.ini` and `hidproxy.log` from the scratch folder afterwards.
