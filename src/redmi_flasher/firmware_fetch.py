"""Official Xiaomi firmware: download, verify, extract, cache.

No proprietary file is shipped with this repository. The tool downloads the official archive published by
Xiaomi for the Redmi PC Speaker, checks its SHA-256, and extracts the requested ``.MVAX`` by its own SHA-256
(so a re-uploaded archive with the same firmware still works). Both firmwares are cached in
``%LOCALAPPDATA%\\redmi-speaker-flasher\\firmware``.

If Xiaomi ever changes the archive and the firmware inside is different too, the download fails with exit
code 4 (SHA-256 mismatch) - the flasher never writes unverified firmware.
"""

import hashlib
import os
import urllib.request
import zipfile

from . import paths as _paths
from .errors import FirmwareError
from .i18n import t

OFFICIAL_ZIP_URL = "https://ics-resources.xiaomi.com/ics-resources/others/668620d50fb9e85d4a50355f.zip"
OFFICIAL_ZIP_SHA256 = "5f75afd640a36aff10b04824e9241c896bd57cdb47e9b23a223c2fdde15775b6"

FIRMWARES = {
    "noremind": {
        "sha256": "06f8e6a1662f3c7c5940f1b2189067aa8ee8da6bc3668567d396e96afc7f9329",
        "crc16": 0x0141,
        "size": 1263405,
        "entry": "YM_BT983(N_REMIND)_E08_20240628_V39_1048B2_0x7331.MVAX",
    },
    "remind": {
        "sha256": "cc553a19c02095950409de509b0806be24351052a827090eece6ad7a086de7d3",
        "crc16": 0x2a88,
        "size": 1263341,
        "entry": "YM_BT983_E08_20240621_V39_1048B2_0xD4E2.MVAX",
    },
}

_CHUNK = 64 * 1024
_UA = "redmi-speaker-flasher (+https://github.com/)"


def _norm_sha(s):
    return s.strip().lower().replace(" ", "")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def cache_dir(cache_dir=None):
    return cache_dir or _paths.firmware_dir()


def cached_path(kind, cache_dir=None):
    return os.path.join(cache_dir if cache_dir else _paths.firmware_dir(), f"{kind}.mvax")


def _download(url, dst, log, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            total = int(r.headers.get("Content-Length") or 0)
            if total:
                log(t("log.fw_downloading", size=total / (1024 * 1024)))
            else:
                log(t("log.fw_downloading", size=0.0))
            done = 0
            next_report = 0.0
            with open(dst, "wb") as f:
                while True:
                    chunk = r.read(_CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        pct = done * 100.0 / total
                        if pct >= next_report:
                            log(t("log.fw_download_progress", done=done / (1024 * 1024),
                                  total=total / (1024 * 1024)))
                            next_report = pct + 20
    except Exception as ex:  # noqa: BLE001 - URLError, HTTPError, OSError, timeout all mean "download failed"
        try:
            os.remove(dst)
        except OSError:
            pass
        raise FirmwareError(t("err.firmware", detail=t("err.fw_download", detail=f"{type(ex).__name__}: {ex}")))


def _download_archive(cache_dir, log, timeout):
    os.makedirs(cache_dir, exist_ok=True)
    archive = os.path.join(cache_dir, "official.zip")
    if os.path.exists(archive):
        try:
            if sha256_file(archive) == OFFICIAL_ZIP_SHA256:
                return archive
        except OSError:
            pass
    part = archive + ".part"
    _download(OFFICIAL_ZIP_URL, part, log, timeout)
    try:
        os.replace(part, archive)
    except OSError:
        archive = part
    return archive


def fetch(kind, *, log=None, debug=None, cache_dir=None, timeout=60.0):
    """Return the path of the cached, SHA-256-verified ``kind`` firmware (``noremind`` or ``remind``)."""
    log = log or (lambda msg: None)
    debug = debug or (lambda msg: None)
    if kind not in FIRMWARES:
        raise FirmwareError(t("err.firmware", detail=t("err.fw_missing_in_zip", kind=kind)))
    expect = FIRMWARES[kind]
    d = cache_dir if cache_dir else _paths.firmware_dir()
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, f"{kind}.mvax")

    if os.path.exists(dst):
        try:
            if sha256_file(dst) == expect["sha256"]:
                log(t("log.fw_cache_hit", path=dst))
                return dst
            debug(f"  cached {dst} has the wrong SHA-256, downloading again")
        except OSError:
            pass

    archive = _download_archive(d, log, timeout)
    try:
        zip_sha = sha256_file(archive)
    except OSError as ex:
        raise FirmwareError(t("err.firmware", detail=t("err.fw_download", detail=str(ex))))
    if zip_sha == OFFICIAL_ZIP_SHA256:
        log(t("log.fw_zip_ok", sha=zip_sha))
    else:
        log(t("log.fw_zip_changed", actual=zip_sha, expected=OFFICIAL_ZIP_SHA256))

    try:
        with zipfile.ZipFile(archive) as z:
            for zi in z.infolist():
                if zi.is_dir() or not zi.filename.lower().endswith(".mvax"):
                    continue
                try:
                    data = z.read(zi)
                except (zipfile.BadZipFile, OSError, RuntimeError) as ex:
                    debug(f"  cannot read {zi.filename!r} from archive: {ex}")
                    continue
                sha = sha256_bytes(data)
                if sha != expect["sha256"]:
                    debug(f"  {zi.filename!r}: sha256 {sha} is not {kind}")
                    continue
                tmp = dst + ".part"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, dst)
                log(t("log.fw_extracted", entry=zi.filename, sha=sha))
                return dst
    except zipfile.BadZipFile as ex:
        raise FirmwareError(t("err.firmware", detail=t("err.fw_download", detail=f"bad zip: {ex}")))

    raise FirmwareError(t("err.firmware", detail=t("err.fw_missing_in_zip", kind=kind)))


def resolve(kind=None, file=None, *, log=None, debug=None, cache_dir=None, timeout=60.0):
    """Resolve the firmware to flash. Returns ``(path, kind)`` where kind is ``"file"`` or an official kind."""
    if file:
        return os.fspath(file), "file"
    kind = kind or "noremind"
    return fetch(kind, log=log, debug=debug, cache_dir=cache_dir, timeout=timeout), kind


def verify_file_sha256(path, expected, name=None):
    """Raise FirmwareError if the file's SHA-256 differs from expected (case-insensitive hex)."""
    actual = sha256_file(path)
    if _norm_sha(actual) != _norm_sha(expected):
        raise FirmwareError(t("err.firmware", detail=t("err.fw_sha", name=name or os.path.basename(path),
                                                       expected=expected, actual=actual)))
    return actual
