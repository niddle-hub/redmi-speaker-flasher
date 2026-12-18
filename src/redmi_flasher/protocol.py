"""FlashBoot upgrade protocol (replay of the vendor tool, with the two bootloader bugs worked around).

Packet flow (all reports are 256 data bytes; every request is answered by GET_REPORT input):

    plan    "cxxx" + fields                       -> answer[8:12] = 0x55 per part to write: Code, Const, Config, FlashBoot
    erase   "codedata" / "constdat"+len+addr      -> wait the erase time, the bus stays silent
    write   blocks 1..n-1, then block 0           -> block = 16 x 256 B, answer[8] == 0x55 = block confirmed
    pause   3.5 s, reopen, plan again             -> answer[9] == 0x55 -> write Const
    final   "upinfo" + "ok"                       -> no answer expected; the speaker reboots

Timing rules that MUST NOT be "improved" (see docs/protocol.md, bug #2):

* after an erase command the bootloader reboots itself if the bus stays silent for ~1 s, so there is no
  margin added to the erase wait and GET_REPORT is bounded by RESP_TIMEOUT_MS = 200 ms;
* erase wait is exactly ``n * 2`` ms for Code (``n * 3`` if n > 499) and ``n * 3`` ms for Const
  (``n * 8`` if n > 499), where n is the number of 4 KiB blocks;
* the only long silence is the 3.5 s pause AFTER Code is fully written and confirmed.
"""

import struct
import time
from dataclasses import dataclass, field

from . import usb_enum
from .errors import DeviceLost, FlashBootProtected, ProtocolError, Stopped
from .i18n import t
from .mvax import BLOCK, PKTS_PER_BLOCK, REPORT_LEN, blocks
from .winerr import GONE_ERRORS, errtext


@dataclass
class Timing:
    """All delays of the protocol in one place. Defaults are the hardware-verified values."""

    resp_timeout_ms: int = 200          # bug #1: answer is already in the buffer after 200 ms
    resp_retry_timeout_ms: int = 500    # second read, only if the first one saw nothing at all
    send_retries: int = 8
    send_retry_delay_s: float = 0.2
    set_report_timeout_ms: int = 5000
    max_bad_blocks: int = 3             # consecutive unconfirmed blocks before giving up
    pkt_delay_code_s: float = 0.001
    pkt_delay_const_s: float = 0.005
    code_pause_ms: int = 3500           # after Code, before reopening
    final_pause_ms: int = 100           # before "upinfo"
    reopen_wait_s: float = 25.0
    boot_wait_s: float = 30.0
    erase_margin_ms: int = 0            # keep 0 - see the module docstring
    quiet_poll_s: float = 0.1

    @classmethod
    def fast(cls):
        """Zero delays for unit tests on a mock transport."""
        return cls(resp_timeout_ms=5, resp_retry_timeout_ms=5, send_retry_delay_s=0.0, set_report_timeout_ms=50,
                   pkt_delay_code_s=0.0, pkt_delay_const_s=0.0, code_pause_ms=0, final_pause_ms=0,
                   reopen_wait_s=0.2, boot_wait_s=0.2, quiet_poll_s=0.005)


def code_erase_ms(n_blocks):
    return n_blocks * (3 if n_blocks > 499 else 2)


def const_erase_ms(n_blocks):
    return n_blocks * (8 if n_blocks > 499 else 3)


def hx(b, n=16):
    return bytes(b[:n]).hex(" ")


@dataclass
class FlashResult:
    ok: bool
    started: bool
    flags: bytes = b""
    blocks_written: int = 0
    unconfirmed: int = 0
    seconds: float = 0.0
    app: dict = None
    parts: list = field(default_factory=list)


class Flasher:
    """Drives one full flash over an already-known bootloader.

    ``open_transport()`` must return a fresh, opened transport object (HidTransport / WinUsbTransport) or
    raise FlasherError. It is called again after the post-Code pause (the device re-enumerates then).
    """

    def __init__(self, fw, open_transport, *, log=None, debug=None, progress=None, stop=None,
                 timing=None, device=usb_enum):
        self.fw = fw
        self.open_transport = open_transport
        self.log = log or (lambda msg: None)
        self.debug = debug or (lambda msg: None)
        self.progress = progress or (lambda frac, text: None)
        self.stop = stop
        self.o = timing or Timing()
        self.device = device
        self.dev = None
        self.total_blocks = blocks(len(fw.app)) + blocks(len(fw.const))
        self.done_blocks = 0
        self.unconfirmed = 0
        self.parts = []

    # -- primitives --------------------------------------------------------------------

    def check_stop(self):
        if self.stop is not None and self.stop.is_set():
            raise Stopped(t("err.stopped"))

    def present(self):
        return self.device.find_bootloader() is not None

    def send(self, data, what):
        for attempt in range(1, self.o.send_retries + 1):
            self.check_stop()
            ok, e, n, ms = self.dev.set_report(data, self.o.set_report_timeout_ms)
            self.debug(f"  SET_REPORT {what} try{attempt}: ok={ok} err={errtext(e)} n={n} {ms:.1f}ms  [{hx(data)}]")
            if ok:
                return ms
            if e in GONE_ERRORS or not self.present():
                raise DeviceLost(t("err.device_lost", detail=f"{what}: {errtext(e)}"))
            self.log(t("log.retry_send", what=what, attempt=attempt, err=errtext(e), ms=ms))
            time.sleep(self.o.send_retry_delay_s)
        raise ProtocolError(t("err.send_failed", what=what, attempts=self.o.send_retries))

    def response(self, what):
        for to in (self.o.resp_timeout_ms, self.o.resp_retry_timeout_ms):
            ok, e, n, ms, data, got = self.dev.get_report(to)
            self.debug(f"  GET_REPORT {what} ({to} ms): ok={ok} err={errtext(e)} n={n} {ms:.1f}ms data={'yes' if got else 'no'} [{hx(data, 16)}]")
            if got:
                return data
            if e in GONE_ERRORS or not self.present():
                raise DeviceLost(t("err.device_lost", detail=f"{what}: {errtext(e)}"))
            self.log(t("log.retry_read", what=what, timeout=to))
        return None

    def wait_quiet(self, ms, why):
        """Keep the bus silent for ms while watching (without USB traffic) that the device stays attached."""
        self.log(t("log.erase_wait", why=why, ms=ms))
        end = time.perf_counter() + ms / 1000.0
        next_check = 0.0
        while True:
            self.check_stop()
            now = time.perf_counter()
            if now >= end:
                break
            if now >= next_check:
                if not self.present():
                    raise DeviceLost(t("err.device_lost", detail=why))
                next_check = now + self.o.quiet_poll_s
            time.sleep(min(0.01, max(0.0, end - now)))

    def reopen(self, why):
        if self.dev is not None:
            self.dev.close()
            self.dev = None
        self.log(t("log.reopen", why=why))
        end = time.time() + self.o.reopen_wait_s
        while time.time() < end:
            self.check_stop()
            if self.device.find_bootloader() is not None:
                time.sleep(min(0.5, self.o.reopen_wait_s))
                try:
                    self.dev = self.open_transport()
                    return
                except Exception as ex:  # noqa: BLE001 - retry until the timeout
                    self.debug(t("log.reopen_failed", detail=str(ex)))
            time.sleep(min(0.3, self.o.reopen_wait_s / 2))
        raise DeviceLost(t("err.device_lost", detail=f"bootloader did not come back ({why})"))

    # -- protocol steps ----------------------------------------------------------------

    def plan(self):
        info = self.fw.info_packet()
        self.log(t("log.plan_sent"))
        self.send(info, "cxxx")
        r = self.response("cxxx answer")
        if r is None:
            raise ProtocolError(t("err.plan_no_response"))
        r = bytes(r).ljust(REPORT_LEN, b"\x00")
        flags = r[8:12]
        names = ["Code", "Const", "Config", "FlashBoot"]
        need = [names[i] for i in range(4) if flags[i] == 0x55]
        self.log(t("log.plan_answer", head=hx(r, 12), need=", ".join(need) or t("log.plan_nothing")))
        if r[:4] != b"cxxx":
            self.log(t("log.plan_bad_magic"))
        return flags

    def write_area(self, name, cmd, data, erase_ms, pkt_delay_s):
        n = blocks(len(data))
        img = data + b"\x00" * (n * BLOCK - len(data))
        self.log(t("log.part_start", part=name, length=len(data), blocks=n))
        self.send(cmd, name + " erase-cmd")
        self.wait_quiet(erase_ms + self.o.erase_margin_ms, f"{name} erase")
        order = list(range(1, n)) + [0]
        bad = 0
        consecutive = 0
        t0 = time.perf_counter()
        for k, b in enumerate(order):
            self.check_stop()
            for i in range(PKTS_PER_BLOCK):
                off = b * BLOCK + i * REPORT_LEN
                self.send(img[off:off + REPORT_LEN], f"{name} block {b} packet {i}")
                if pkt_delay_s:
                    time.sleep(pkt_delay_s)
            r = self.response(f"{name} block {b}")
            good = r is not None and len(r) > 8 and r[8] == 0x55
            if good:
                consecutive = 0
            else:
                bad += 1
                self.unconfirmed += 1
                consecutive += 1
                self.log(t("log.block_unconfirmed", block=b, answer=hx(r, 12) if r else "-"))
            self.done_blocks += 1
            if consecutive >= self.o.max_bad_blocks:
                raise ProtocolError(t("err.bad_blocks", part=name, count=consecutive))
            self.progress(self.done_blocks / self.total_blocks, f"{name}: block {k + 1}/{n}")
            if k % 16 == 0 or k == n - 1:
                self.log(t("log.progress", part=name, k=k + 1, n=n, elapsed=time.perf_counter() - t0, bad=bad))
        if bad:
            raise ProtocolError(t("err.unconfirmed", part=name, count=bad))
        self.parts.append(name)
        self.log(t("log.part_done", part=name))

    # -- top level ---------------------------------------------------------------------

    def run(self):
        fw = self.fw
        for line in fw.summary():
            self.log(line)
        t_start = time.perf_counter()
        flags = b""
        try:
            self.dev = self.open_transport()
            flags = self.plan()
            if flags[3] == 0x55:
                raise FlashBootProtected(t("err.flashboot"))
            if flags[0] == 0x55:
                cmd = bytearray(REPORT_LEN)
                cmd[0:8] = b"codedata"
                n = blocks(len(fw.app))
                self.write_area("Code", bytes(cmd), fw.app, code_erase_ms(n), self.o.pkt_delay_code_s)
                self.wait_quiet(self.o.code_pause_ms, t("log.pause_code", ms=self.o.code_pause_ms))
                self.reopen("after Code")
                flags = self.plan()
                if flags[3] == 0x55:
                    raise FlashBootProtected(t("err.flashboot"))
            if fw.const and flags[1] == 0x55:
                cmd = bytearray(REPORT_LEN)
                cmd[0:8] = b"constdat"
                struct.pack_into("<II", cmd, 8, len(fw.const), fw.const_addr)
                n = blocks(len(fw.const))
                self.write_area("Const", bytes(cmd), fw.const, const_erase_ms(n), self.o.pkt_delay_const_s)
            if self.o.final_pause_ms:
                time.sleep(self.o.final_pause_ms / 1000.0)
            fin = bytearray(REPORT_LEN)
            fin[0:6] = b"upinfo"
            fin[8:10] = b"ok"
            self.log(t("log.final_sent"))
            try:
                self.send(bytes(fin), "upinfo")
            except DeviceLost:
                self.log(t("log.final_gone"))
            except ProtocolError:
                # STALL / no answer after "upinfo" is also what a rebooting device looks like.
                self.log(t("log.final_gone"))
        finally:
            if self.dev is not None:
                try:
                    self.dev.close()
                except Exception:  # noqa: BLE001
                    pass
                self.dev = None

        self.progress(1.0, t("log.checking"))
        self.log(t("log.wait_boot", seconds=int(self.o.boot_wait_s)))
        deadline = time.time() + self.o.boot_wait_s
        app = None
        while time.time() < deadline:
            self.check_stop()
            app = self.device.find_app()
            if app is not None:
                self.log(t("log.ready", instance=app["instance"]))
                break
            time.sleep(min(0.5, max(0.01, self.o.boot_wait_s / 4)))
        if app is None:
            if self.device.find_bootloader() is not None:
                self.log(t("log.bootloader_stays"))
            else:
                self.log(t("log.not_appeared", seconds=int(self.o.boot_wait_s)))
        return FlashResult(ok=app is not None, started=app is not None, flags=flags, blocks_written=self.done_blocks,
                           unconfirmed=self.unconfirmed, seconds=time.perf_counter() - t_start, app=app,
                           parts=list(self.parts))


def diagnose(fw, open_transport, *, log=None, debug=None, timing=None):
    """Talk to the bootloader without writing anything to flash: read probes, plan packet, plan answer.

    Returns a dict with the transport, the read channel that delivered data, the raw answer and the parts
    the bootloader asks to write. Raises ProtocolError if the bootloader does not answer the plan packet.
    """
    log = log or (lambda msg: None)
    debug = debug or (lambda msg: None)
    o = timing or Timing()
    dev = open_transport()
    try:
        transport = getattr(dev, "name", "unknown")
        if hasattr(dev, "read_int"):
            try:
                r = dev.read_int(o.resp_timeout_ms)
            except Exception as ex:  # noqa: BLE001 - a probe must never abort diagnostics
                debug(f"  interrupt IN probe: {ex}")
                r = None
            if r is not None:
                log(t("log.diag_int_before", ok=bool(r[0]), err=errtext(r[1]), n=len(r[2])))
        info = fw.info_packet()
        ok, e, n, ms = dev.set_report(info, o.set_report_timeout_ms)
        log(t("log.diag_set", ok=ok, err=errtext(e), n=n, ms=ms))
        if not ok:
            raise ProtocolError(t("err.send_failed", what="cxxx", attempts=1))
        if hasattr(dev, "read_int"):
            try:
                r = dev.read_int(min(300, max(150, o.resp_timeout_ms)))
            except Exception as ex:  # noqa: BLE001
                debug(f"  interrupt IN probe after cxxx: {ex}")
                r = None
            if r is not None:
                log(t("log.diag_int_after", ok=bool(r[0]), err=errtext(r[1]), n=len(r[2]), head=hx(r[2], 16)))
        data = None
        for attempt, timeout in enumerate((o.resp_timeout_ms, o.resp_retry_timeout_ms)):
            ok, e, n, ms, payload, got = dev.get_report(timeout)
            log(t("log.diag_get", timeout=timeout, ok=ok, err=errtext(e), n=n, ms=ms,
                  got=t("log.diag_yes") if got else t("log.diag_no"), head=hx(payload, 16)))
            if got:
                data = bytes(payload).ljust(REPORT_LEN, b"\x00")
                break
            if attempt == 0:
                log(t("log.diag_retry"))
                ok, e, n, ms = dev.set_report(info, o.set_report_timeout_ms)
                log(t("log.diag_set", ok=ok, err=errtext(e), n=n, ms=ms))
        if data is None:
            raise ProtocolError(t("err.plan_no_response"))
        flags = data[8:12]
        names = ["Code", "Const", "Config", "FlashBoot"]
        need = [names[i] for i in range(4) if flags[i] == 0x55]
        channel = getattr(dev, "_channel", None) or ("control" if transport == "winusb" else "?")
        log(t("log.diag_done", transport=transport, channel=channel, head=hx(data, 16),
              need=", ".join(need) or t("log.plan_nothing")))
        return {
            "transport": transport,
            "channel": channel,
            "plan_ok": True,
            "plan_answer": hx(data, 16),
            "flags": flags.hex(" "),
            "need": need,
            "would_write_flashboot": flags[3] == 0x55,
        }
    finally:
        try:
            dev.close()
        except Exception:  # noqa: BLE001
            pass
