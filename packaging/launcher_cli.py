"""PyInstaller entry point for RedmiSpeakerFlasher-CLI.exe (console CLI for humans and AI agents).

Build with:

    python -m PyInstaller --onefile --console --paths src --name RedmiSpeakerFlasher-CLI packaging/launcher_cli.py

or simply run packaging/build.ps1.  The frozen executable accepts the same arguments and prints the same
JSON event stream and exit codes as ``python -m redmi_flasher`` (see AGENTS.md).
"""

import sys

from redmi_flasher.cli import main

if __name__ == "__main__":
    sys.exit(main())
