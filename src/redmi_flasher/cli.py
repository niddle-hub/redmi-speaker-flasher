"""Command line interface for humans and agents.

Every command accepts ``--json`` (before or after the command name). With ``--json`` stdout carries exactly
one JSON object per line:

    {"event": "log", "message": "..."}                 human-readable progress log (also echoed to stderr)
    {"event": "progress", "percent": 12.3, "text": ..}  progress of a flash
    {"event": "result", ...}                            final machine-readable result (always the last line on success)
    {"event": "error", "exit_code": N, "message": ...}  on failure (process exit code is N as well)

``detect`` prints its device state as a single JSON object (no "event" wrapper) and exits 0 even when the
speaker is absent. See AGENTS.md for the full contract.
"""

import argparse
import json
import os
import signal
import sys
import threading
import time
import traceback

from . import __version__, firmware_fetch, rename as rename_mod, session, usb_enum
from .errors import DeviceDidNotStart, DeviceNotFound, FlasherError, Stopped
from .i18n import detect_lang, set_lang, t
from .logbook import Logbook
from .mvax import Firmware
from .protocol import Timing


class Emitter:
    def __init__(self, json_mode):
        self.json_mode = json_mode
        self.json_logs = True      # False for `detect`: stdout must carry only the flat state object
        self._bucket = -1

    def _json(self, obj):
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def log_sink(self, line):
        if self.json_mode:
            if self.json_logs:
                self._json({"event": "log", "message": line})
            print(line, file=sys.stderr, flush=True)
        else:
            print(line, flush=True)

    def progress(self, frac, text):
        frac = max(0.0, min(1.0, frac))
        if self.json_mode:
            self._json({"event": "progress", "percent": round(frac * 100, 1), "text": text})
            return
        bucket = int(frac * 10)
        if bucket != self._bucket or frac >= 1.0:
            self._bucket = bucket
            print(f"{frac * 100:3.0f}%  {text}", file=sys.stderr, flush=True)

    def result(self, obj):
        if self.json_mode:
            self._json(obj)

    def error(self, ex):
        if self.json_mode:
            self._json({"event": "error", "exit_code": ex.exit_code, "error_type": type(ex).__name__,
                        "message": ex.message})
        print(f"ERROR: {ex.message}", file=sys.stderr, flush=True)


def _source_text(kind):
    return t("fw.source.file") if kind == "file" else t("fw.source.official")


def _log_firmware(logger, fw, path, kind):
    logger.info(t("log.fw_source", kind=t(f"fw.kind.{kind}"), source=_source_text(kind),
                  path=os.path.abspath(path), sha=fw.sha256))


# --------------------------------------------------------------------------- commands


def cmd_detect(args, logger, out, stop):
    out.json_logs = False  # `detect --json` prints exactly one flat JSON object on stdout
    st = usb_enum.detect()
    if st["state"] == "app":
        logger.info(t("log.state_app", instance=st.get("instance") or "?"))
    elif st["state"] == "bootloader":
        logger.info(t("log.state_boot", driver=st.get("driver") or "?", transport=st.get("transport") or "none"))
    else:
        logger.info(t("log.state_absent"))
    result = dict(st)
    result.update({"ok": True, "tool": "redmi-flasher", "version": __version__, "log": logger.path})
    out.result(result)
    return 0


def cmd_flash(args, logger, out, stop, firmware_kind=None):
    path, kind = firmware_fetch.resolve(kind=firmware_kind or getattr(args, "firmware", None),
                                        file=getattr(args, "file", None), log=logger.info, debug=logger.debug)
    fw = Firmware(path)
    _log_firmware(logger, fw, path, kind)
    timing = Timing()
    t0 = time.perf_counter()
    res = session.flash(fw, allow_jump=not getattr(args, "no_jump", False), log=logger.info, debug=logger.debug,
                        progress=out.progress, stop=stop, timing=timing)
    total = time.perf_counter() - t0
    after = usb_enum.detect()
    result = {
        "event": "result",
        "command": "flash",
        "ok": bool(res.ok),
        "firmware": kind,
        "path": os.path.abspath(path),
        "sha256": fw.sha256,
        "started": bool(res.started),
        "state": after["state"],
        "instance": after.get("instance"),
        "parts": res.parts,
        "blocks_written": res.blocks_written,
        "unconfirmed": res.unconfirmed,
        "seconds": round(res.seconds, 2),
        "total_seconds": round(total, 2),
        "log": logger.path,
    }
    if not res.ok:
        out.result(result)
        raise DeviceDidNotStart(t("err.not_started", seconds=int(round(timing.boot_wait_s))))
    logger.info(t("log.done", seconds=total))
    out.result(result)
    return 0


def cmd_restore_voice(args, logger, out, stop):
    args.file = None
    args.firmware = None
    return cmd_flash(args, logger, out, stop, firmware_kind="remind")


def cmd_diag(args, logger, out, stop):
    path, kind = firmware_fetch.resolve(kind=args.firmware or "noremind", file=args.file,
                                        log=logger.info, debug=logger.debug)
    fw = Firmware(path)
    _log_firmware(logger, fw, path, kind)
    res = session.diagnose_device(fw, jump=bool(args.jump), log=logger.info, debug=logger.debug)
    result = {"event": "result", "command": "diag", "ok": True, "state": "bootloader",
              "firmware": kind, "sha256": fw.sha256}
    result.update(res)
    result["log"] = logger.path
    out.result(result)
    return 0


def cmd_rename(args, logger, out, stop):
    name = rename_mod.validate_name(args.name)
    res = rename_mod.rename(name, keyword=args.keyword, dry_run=bool(args.dry_run), log=logger.info,
                            debug=logger.debug)
    out.result({"event": "result", "command": "rename", "ok": True, "dry_run": bool(args.dry_run),
                "name": name, "endpoints": res, "log": logger.path})
    return 0


def cmd_fw_info(args, logger, out, stop):
    path, kind = firmware_fetch.resolve(kind=args.firmware or "noremind", file=args.file,
                                        log=logger.info, debug=logger.debug)
    fw = Firmware(path)
    for line in fw.summary():
        logger.info(line)
    out.result({
        "event": "result",
        "command": "fw-info",
        "ok": True,
        "firmware": kind,
        "path": os.path.abspath(path),
        "sha256": fw.sha256,
        "size": fw.size,
        "crc16": fw.file_crc,
        "flashboot_len": fw.flashboot_len,
        "app_off": fw.app_off,
        "app_bytes": len(fw.app),
        "const_bytes": len(fw.const),
        "const_addr": fw.const_addr,
        "encrypted": fw.enc,
        "code_blocks": fw.blocks_code,
        "const_blocks": fw.blocks_const,
        "info_packet": fw.info_packet().hex(),
        "log": logger.path,
    })
    return 0


# --------------------------------------------------------------------------- parser


def build_parser():
    p = argparse.ArgumentParser(
        prog="redmi-flasher",
        description="Flasher for the Redmi PC Speaker (Redmi 电脑音箱, MV-Silicon BP10): remove or restore "
                    "the startup voice over USB, no Zadig needed.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--json", action="store_true", help="machine-readable output: one JSON object per line on stdout")
    p.add_argument("--lang", choices=("en", "ru"), default=None, help="message language (default: from Windows)")
    sub = p.add_subparsers(dest="command", required=True)

    def add_common(sp):
        # Accept --json / --lang after the command name as well (e.g. `redmi-flasher detect --json`).
        sp.add_argument("--json", dest="json_cmd", action="store_true", default=argparse.SUPPRESS,
                        help="machine-readable JSON output (same as the global --json)")
        sp.add_argument("--lang", dest="lang_cmd", choices=("en", "ru"), default=argparse.SUPPRESS,
                        help="message language (same as the global --lang)")

    sp = sub.add_parser("detect", help="show where the speaker is (audio mode / bootloader / absent)")
    add_common(sp)
    sp.set_defaults(func=cmd_detect)

    sp = sub.add_parser("diag", help="bootloader diagnostics without writing to flash")
    add_common(sp)
    sp.add_argument("--jump", action="store_true",
                    help="if the speaker is in audio mode, restart it into the bootloader first (interrupts audio)")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--file", help="local .mvax file whose plan packet (cxxx) is sent to the bootloader")
    g.add_argument("--firmware", choices=("noremind", "remind"),
                   help="official firmware whose plan packet is sent (default: noremind)")
    sp.set_defaults(func=cmd_diag)

    sp = sub.add_parser("flash", help="flash the speaker (jumps into the bootloader, writes, waits for restart)")
    add_common(sp)
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--firmware", choices=("noremind", "remind"),
                   help="noremind: no startup voice (official); remind: factory startup voice")
    g.add_argument("--file", help="local .mvax firmware file")
    sp.add_argument("--no-jump", action="store_true",
                    help="do not send the bootloader command; work only if the speaker is already in 0000:2244")
    sp.set_defaults(func=cmd_flash)

    sp = sub.add_parser("restore-voice", help="same as `flash --firmware remind` (brings the startup voice back)")
    add_common(sp)
    sp.add_argument("--no-jump", action="store_true", help="do not send the bootloader command")
    sp.set_defaults(func=cmd_restore_voice)

    sp = sub.add_parser("rename", help="rename the speaker in Windows (no admin rights, applied after replug)")
    add_common(sp)
    sp.add_argument("--name", required=True, help="new display name (1..63 characters)")
    sp.add_argument("--keyword", default=rename_mod.DEFAULT_KEYWORD,
                    help="rename audio endpoints whose current name contains this (default: Redmi)")
    sp.add_argument("--dry-run", action="store_true", help="only show what would be renamed")
    sp.set_defaults(func=cmd_rename)

    sp = sub.add_parser("fw-info", help="validate a firmware file or the official download and print its plan")
    add_common(sp)
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--file", help="local .mvax firmware file")
    g.add_argument("--firmware", nargs="?", const="noremind", choices=("noremind", "remind"),
                   help="official firmware to fetch and inspect (default: noremind)")
    sp.set_defaults(func=cmd_fw_info)

    return p


def _force_utf8_stdio():
    """Make stdout/stderr UTF-8 even when redirected on a non-UTF-8 Windows locale.

    Messages can contain Chinese (archive member names, the device name), so the legacy ANSI code page would
    raise UnicodeEncodeError on a pipe or a file. ``errors="replace"`` guarantees the CLI never crashes on
    output. Pytest/IDLE stream replacements have no ``reconfigure`` and are simply left alone.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv=None):
    _force_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    json_mode = bool(getattr(args, "json", False) or getattr(args, "json_cmd", False))
    lang = getattr(args, "lang_cmd", None) or getattr(args, "lang", None)
    set_lang(lang or detect_lang())

    out = Emitter(json_mode)
    logger = Logbook(prefix=args.command, sink=out.log_sink)
    stop = threading.Event()
    old_int = None
    if threading.current_thread() is threading.main_thread():
        try:
            old_int = signal.getsignal(signal.SIGINT)
            signal.signal(signal.SIGINT, lambda *_: stop.set())
        except (ValueError, OSError):
            old_int = None

    try:
        header = t("log.run_header", version=__version__, command=args.command)
        if logger.path:
            header += f"  [log: {logger.path}]"
        logger.debug(header)
        return args.func(args, logger, out, stop)
    except FlasherError as ex:
        logger.note(t("ui.error_line", message=ex.message))
        out.error(ex)
        return ex.exit_code
    except KeyboardInterrupt:
        stop.set()
        ex = Stopped(t("err.interrupted"))
        logger.note(t("ui.error_line", message=ex.message))
        out.error(ex)
        return ex.exit_code
    except Exception as ex:  # noqa: BLE001 - last line of defence: turn bugs into exit code 1 + traceback in log
        logger.debug(traceback.format_exc())
        err = FlasherError(t("err.other", detail=f"{type(ex).__name__}: {ex}"))
        logger.note(t("ui.error_line", message=err.message))
        out.error(err)
        return err.exit_code
    finally:
        if old_int is not None:
            try:
                signal.signal(signal.SIGINT, old_int)
            except (ValueError, OSError):
                pass
        logger.close()


if __name__ == "__main__":
    sys.exit(main())
