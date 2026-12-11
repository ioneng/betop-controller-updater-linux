"""Native libusb Microsoft OS Descriptor (XUSB10) handshake for BEITONG KP-series devices.

Without this read during enumeration, KP-series controllers time out (~1.5-1.9s) and
re-enumerate as Nintendo Switch Pro controllers (057e:2009).
"""
from __future__ import annotations

import ctypes
import struct
import time
from dataclasses import dataclass
from typing import Iterable, Optional

from .catalog import BETOP_VID, all_xusb10_pids


@dataclass(frozen=True)
class HandshakeResult:
    vid: int
    pid: int
    success: bool
    vendor_code: Optional[int] = None
    compat_id: str = ""
    detail: str = ""


def _load_libusb():
    lib = ctypes.CDLL("libusb-1.0.so.0")

    lib.libusb_init.argtypes = [ctypes.c_void_p]
    lib.libusb_init.restype = ctypes.c_int

    lib.libusb_exit.argtypes = [ctypes.c_void_p]
    lib.libusb_exit.restype = None

    lib.libusb_open_device_with_vid_pid.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint16,
        ctypes.c_uint16,
    ]
    lib.libusb_open_device_with_vid_pid.restype = ctypes.c_void_p

    lib.libusb_close.argtypes = [ctypes.c_void_p]
    lib.libusb_close.restype = None

    lib.libusb_control_transfer.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint8,
        ctypes.c_uint8,
        ctypes.c_uint16,
        ctypes.c_uint16,
        ctypes.c_void_p,
        ctypes.c_uint16,
        ctypes.c_uint,
    ]
    lib.libusb_control_transfer.restype = ctypes.c_int
    return lib


def lock_xinput_device(
    vid: int = BETOP_VID,
    pid: int = 0x5133,
    retries: int = 10,
    retry_delay: float = 0.02,
) -> HandshakeResult:
    """Perform the MSFT100 (0x03EE) -> Extended Compat ID (XUSB10) control reads on EP0."""
    try:
        lib = _load_libusb()
    except OSError as exc:
        return HandshakeResult(vid, pid, False, detail=f"libusb-1.0 not available: {exc}")

    ctx = ctypes.c_void_p()
    rc = lib.libusb_init(ctypes.byref(ctx))
    if rc != 0:
        return HandshakeResult(vid, pid, False, detail=f"libusb_init failed: {rc}")

    try:
        handle = None
        for _ in range(max(1, retries)):
            handle = lib.libusb_open_device_with_vid_pid(ctx, vid, pid)
            if handle:
                break
            time.sleep(retry_delay)

        if not handle:
            return HandshakeResult(vid, pid, False, detail="Device not openable (not connected or permissions)")

        try:
            os_str = (ctypes.c_ubyte * 64)()
            n = lib.libusb_control_transfer(handle, 0x80, 0x06, 0x03EE, 0x0000, os_str, 18, 250)
            raw_os = bytes(os_str[: max(0, n)])

            vendor_codes: list[int] = []
            if (
                n >= 17
                and raw_os[0] == 0x12
                and raw_os[1] == 0x03
                and raw_os[2:16] == b"M\x00S\x00F\x00T\x001\x000\x000\x00"
            ):
                vendor_codes.append(raw_os[16])
            else:
                vendor_codes.extend([0xEE, 0x20, 0x01, 0x90])

            for vc in vendor_codes:
                hdr = (ctypes.c_ubyte * 16)()
                n1 = lib.libusb_control_transfer(handle, 0xC0, vc, 0x0000, 0x0004, hdr, 16, 250)
                raw_hdr = bytes(hdr[: max(0, n1)])
                total_len = 40
                if n1 >= 4:
                    total_len = max(16, min(struct.unpack_from("<I", raw_hdr, 0)[0], 256))

                full = (ctypes.c_ubyte * total_len)()
                n2 = lib.libusb_control_transfer(handle, 0xC0, vc, 0x0000, 0x0004, full, total_len, 250)
                raw_full = bytes(full[: max(0, n2)])
                if n2 >= 24:
                    compat = raw_full[18:26].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
                    prop = (ctypes.c_ubyte * 10)()
                    lib.libusb_control_transfer(handle, 0xC1, vc, 0x0000, 0x0005, prop, 10, 150)
                    return HandshakeResult(
                        vid=vid,
                        pid=pid,
                        success=True,
                        vendor_code=vc,
                        compat_id=compat,
                        detail=f"MSFT100 vendor_code=0x{vc:02x}, compat={compat!r}",
                    )
            return HandshakeResult(vid, pid, False, detail=f"Extended Compat ID read failed (0x03EE n={n})")
        finally:
            lib.libusb_close(handle)
    finally:
        lib.libusb_exit(ctx)


def lock_all_connected_xinput(pids: Optional[Iterable[int]] = None) -> list[HandshakeResult]:
    """Attempt XUSB10 lock on any currently present BEITONG KP-series devices."""
    results: list[HandshakeResult] = []
    target_pids = tuple(pids) if pids is not None else all_xusb10_pids()
    for pid in target_pids:
        res = lock_xinput_device(BETOP_VID, pid, retries=1)
        if res.success:
            results.append(res)
    return results
