"""Pure Linux /dev/hidraw* discovery and non-blocking 64-byte HID transport."""
from __future__ import annotations

import errno
import os
import pathlib
import select
import time
from dataclasses import dataclass
from typing import Optional

from .catalog import BETOP_BOOT_VID, BETOP_VID, MatchedHardware, match_usb_id


@dataclass(frozen=True)
class HidDeviceInfo:
    hidraw_path: str
    sysfs_path: str
    vid: int
    pid: int
    product_name: str
    phys: str
    usage_pairs: tuple[tuple[int, int], ...]
    accessible: bool
    matched: Optional[MatchedHardware]

    @property
    def has_betop_vendor_usage(self) -> bool:
        target = (
            (self.matched.model.hid_usage_page, self.matched.model.hid_usage)
            if self.matched
            else (0x00FF, 0x0003)
        )
        return target in self.usage_pairs


def parse_hid_top_usages(report_desc: bytes) -> tuple[tuple[int, int], ...]:
    """Extract (UsagePage, Usage) pairs for Application Collections from a HID Report Descriptor."""
    pairs: list[tuple[int, int]] = []
    usage_page = 0
    pending_usages: list[int] = []
    i = 0
    n = len(report_desc)
    while i < n:
        b = report_desc[i]
        i += 1
        if b == 0xFE:  # Long item
            if i + 1 >= n:
                break
            data_len = report_desc[i]
            i += 2 + data_len
            continue
        size_code = b & 0x03
        data_len = 4 if size_code == 3 else size_code
        item_type = (b >> 2) & 0x03
        tag = (b >> 4) & 0x0F
        if i + data_len > n:
            break
        val = int.from_bytes(report_desc[i : i + data_len], "little") if data_len else 0
        i += data_len

        if item_type == 1 and tag == 0x0:  # Global: Usage Page
            usage_page = val
        elif item_type == 2 and tag == 0x0:  # Local: Usage
            if data_len == 4:
                pending_usages.append(val & 0xFFFF)
                usage_page = (val >> 16) & 0xFFFF
            else:
                pending_usages.append(val)
        elif item_type == 0 and tag == 0xA:  # Main: Collection
            if val == 0x01 and pending_usages:  # Application collection
                pairs.append((usage_page, pending_usages[0]))
            pending_usages.clear()
        elif item_type == 0:  # Any other Main item clears local usages
            pending_usages.clear()
    return tuple(pairs)


def scan_betop_hidraw_devices() -> list[HidDeviceInfo]:
    """Enumerate all Linux /dev/hidraw* nodes belonging to BEITONG normal or bootloader VIDs."""
    base = pathlib.Path("/sys/class/hidraw")
    if not base.exists():
        return []

    found: list[HidDeviceInfo] = []
    for entry in sorted(base.iterdir()):
        uevent_path = entry / "device" / "uevent"
        if not uevent_path.exists():
            continue
        try:
            uevent_text = uevent_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        kv: dict[str, str] = {}
        for line in uevent_text.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                kv[k.strip()] = v.strip()

        hid_id = kv.get("HID_ID", "")
        parts = hid_id.split(":")
        if len(parts) != 3:
            continue
        try:
            vid = int(parts[1], 16)
            pid = int(parts[2], 16)
        except ValueError:
            continue

        if vid not in (BETOP_VID, BETOP_BOOT_VID):
            continue

        rdesc_path = entry / "device" / "report_descriptor"
        usage_pairs: tuple[tuple[int, int], ...] = ()
        if rdesc_path.exists():
            try:
                usage_pairs = parse_hid_top_usages(rdesc_path.read_bytes())
            except OSError:
                pass

        dev_path = f"/dev/{entry.name}"
        accessible = os.access(dev_path, os.R_OK | os.W_OK)
        matched = match_usb_id(vid, pid)

        found.append(
            HidDeviceInfo(
                hidraw_path=dev_path,
                sysfs_path=str(entry.resolve()),
                vid=vid,
                pid=pid,
                product_name=kv.get("HID_NAME", f"{vid:04x}:{pid:04x}"),
                phys=kv.get("HID_PHYS", ""),
                usage_pairs=usage_pairs,
                accessible=accessible,
                matched=matched,
            )
        )

    # Prefer nodes exposing BEITONG's vendor HID usage page (0x00FF:0x0003)
    found.sort(key=lambda d: (not d.has_betop_vendor_usage, d.hidraw_path))
    return found


def detect_switch_fallback() -> list[tuple[str, str]]:
    """Detect if a BEITONG controller fell back to Nintendo Switch Pro mode (057e:2009)."""
    base = pathlib.Path("/sys/class/hidraw")
    if not base.exists():
        return []
    hits: list[tuple[str, str]] = []
    for entry in sorted(base.iterdir()):
        uevent_path = entry / "device" / "uevent"
        if not uevent_path.exists():
            continue
        try:
            txt = uevent_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "0000057E:00002009" in txt.upper() and ("BEITONG" in txt.upper() or "BTP-" in txt.upper()):
            name = ""
            for line in txt.splitlines():
                if line.startswith("HID_NAME="):
                    name = line.split("=", 1)[1].strip()
            hits.append((f"/dev/{entry.name}", name or "BEITONG NS Switch Fallback"))
    return hits


class HidRawTransport:
    """Context-managed /dev/hidraw* reader/writer for 64-byte HID reports."""

    def __init__(self, path: str):
        self.path = path
        self._fd: Optional[int] = None

    def open(self) -> None:
        if self._fd is None:
            self._fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None

    def __enter__(self) -> "HidRawTransport":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def drain(self, max_packets: int = 64) -> None:
        assert self._fd is not None
        for _ in range(max_packets):
            r, _, _ = select.select([self._fd], [], [], 0.0)
            if not r:
                break
            try:
                os.read(self._fd, 64)
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    break
                raise

    def write_report(self, packet: bytes) -> int:
        assert self._fd is not None
        if len(packet) != 64:
            if len(packet) < 64:
                packet = packet + bytes(64 - len(packet))
            else:
                raise ValueError(f"HID report must be <= 64 bytes, got {len(packet)}")
        return os.write(self._fd, packet)

    def read_report(self, timeout: float = 0.2) -> Optional[bytes]:
        assert self._fd is not None
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            r, _, _ = select.select([self._fd], [], [], remaining)
            if not r:
                return None
            try:
                data = os.read(self._fd, 64)
                if data:
                    return data
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    continue
                raise


def wait_for_hidraw(
    vid: int,
    pid: int,
    usage_page: int = 0x00FF,
    usage: int = 0x0003,
    timeout: float = 15.0,
    poll_interval: float = 0.15,
) -> Optional[HidDeviceInfo]:
    """Wait for a specific VID:PID hidraw device with expected usage pair and R/W permissions."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for dev in scan_betop_hidraw_devices():
            if dev.vid == vid and dev.pid == pid and dev.accessible:
                if not dev.usage_pairs or (usage_page, usage) in dev.usage_pairs:
                    return dev
        time.sleep(poll_interval)
    return None
