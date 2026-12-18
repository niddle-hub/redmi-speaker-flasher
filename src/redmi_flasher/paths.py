"""Where the flasher keeps its cache and logs.

Everything lives under one per-user directory:

* Windows: ``%LOCALAPPDATA%\\redmi-speaker-flasher``
* other OS (unit tests only): ``$XDG_DATA_HOME/redmi-speaker-flasher`` or ``~/.local/share/redmi-speaker-flasher``

Set ``REDMI_FLASHER_DATA_DIR`` to move everything somewhere else (portable USB stick, CI, tests).
"""

import os

APP_DIR_NAME = "redmi-speaker-flasher"


def data_dir():
    env = os.environ.get("REDMI_FLASHER_DATA_DIR", "").strip()
    if env:
        return os.path.abspath(os.path.expanduser(env))
    base = os.environ.get("LOCALAPPDATA", "").strip()
    if not base:
        base = os.environ.get("XDG_DATA_HOME", "").strip()
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, APP_DIR_NAME)


def logs_dir():
    return os.path.join(data_dir(), "logs")


def firmware_dir():
    return os.path.join(data_dir(), "firmware")
