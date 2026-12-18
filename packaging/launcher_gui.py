"""PyInstaller entry point for RedmiSpeakerFlasher-GUI.exe (windowed GUI, no console).

Build with:

    python -m PyInstaller --onefile --windowed --paths src --name RedmiSpeakerFlasher-GUI packaging/launcher_gui.py

or simply run packaging/build.ps1.  The frozen executable is self-contained (stdlib + tkinter only) and
does not need Python installed on the target machine.
"""

import sys

from redmi_flasher.gui import main

if __name__ == "__main__":
    sys.exit(main())
