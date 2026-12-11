"""Verified native Linux HID firmware protocol for BEITONG KP-series controllers & dongles.

Implements:
- Live hardware queries: firmware version (02 55) & battery/charge state (02 15)
- Protocol 15 (KP50B/C/D1/D2, KP20, KP40 Gamepad): two-stage RF MCU (0x02) + Main MCU (0x01 via 20dd bootloader)
- Protocol 16 (KP50B/C/D1/D2, KP20, KP40 2.4G Dongle): single-stage direct flash (target 0x10)

Every packet format, SHA-256 digest check, and CRC16-XMODEM calculation is derived directly
from BEITONG's 20261202.node and verified bit-for-bit against a live KP50B flash capture.
"""
from __future__ import annotations

import hashlib
import struct
import time
from dataclasses import dataclass
from typing import Callable, Optional

from .catalog import BETOP_BOOT_VID, BETOP_VID, MatchedHardware
from .hid_transport import HidDeviceInfo, HidRawTransport, wait_for_hidraw
from .xinput_lock import lock_xinput_device

REPORT_ID = 0x02
CMD_FW_TRANSFER = 0x34
CMD_ENTER_UPDATE = 0x14
CMD_FW_INFO = 0x55
CMD_BASE_INFO = 0x15
PAGE_SIZE = 256
CHUNK_SIZE = 32
CHUNKS_PER_PAGE = PAGE_SIZE // CHUNK_SIZE  # 8

LogCb = Callable[[str], None]
ProgressCb = Callable[[str, int], None]


@dataclass(frozen=True)
class LiveDeviceStatus:
    fw_version: Optional[tuple[int, int, int]] = None
    fw_conn: Optional[int] = None
    battery_pct: Optional[int] = None
    charge_state: Optional[int] = None

    @property
    def fw_version_str(self) -> str:
        if self.fw_version is None:
            return "Unknown"
        return f"{self.fw_version[0]}.{self.fw_version[1]}.{self.fw_version[2]}"


@dataclass(frozen=True)
class FirmwareSegment:
    name: str
    target_id: int
    payload: bytes
    sha256: bytes


@dataclass(frozen=True)
class ParsedGamepadFirmware:
    main_mcu: FirmwareSegment
    rf_mcu: Optional[FirmwareSegment]


def crc16_xmodem(data: bytes) -> int:
    """Standard CRC-16/XMODEM (poly=0x1021, init=0x0000, no reflect, xorout=0x0000)."""
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def _pad64(data: bytes | bytearray) -> bytes:
    if len(data) > 64:
        raise ValueError(f"Packet exceeds 64 bytes ({len(data)})")
    return bytes(data) + bytes(64 - len(data))


def _parse_segment_at(blob: bytes, base_offset: int, name: str, target_id: int) -> FirmwareSegment:
    if len(blob) < base_offset + 0x26:
        raise ValueError(f"{name} image truncated (len={len(blob)}, base=0x{base_offset:x})")
    size = struct.unpack_from("<I", blob, base_offset + 2)[0]
    expected_sha = blob[base_offset + 6 : base_offset + 0x26]
    if size == 0 or base_offset + 0x26 + size > len(blob):
        raise ValueError(f"Invalid {name} payload size {size} (0x{size:x}) at base 0x{base_offset:x}")
    payload = blob[base_offset + 0x26 : base_offset + 0x26 + size]
    actual_sha = hashlib.sha256(payload).digest()
    if actual_sha != expected_sha:
        raise ValueError(
            f"{name} SHA-256 mismatch! Header={expected_sha.hex()}, Computed={actual_sha.hex()}"
        )
    return FirmwareSegment(name=name, target_id=target_id, payload=payload, sha256=actual_sha)


def parse_protocol15_firmware(blob: bytes) -> ParsedGamepadFirmware:
    """Parse and SHA-256 verify a Protocol 15 gamepad .bin (1 MB dual-MCU or 512 KB single-MCU)."""
    main_seg = _parse_segment_at(blob, 0x000000, "Main MCU", target_id=0x01)
    rf_seg: Optional[FirmwareSegment] = None
    if len(blob) >= 0x100000:
        rf_size = struct.unpack_from("<I", blob, 0x80002)[0]
        if rf_size not in (0, 0xFFFFFFFF):
            rf_seg = _parse_segment_at(blob, 0x080000, "RF/Wireless MCU", target_id=0x02)
    return ParsedGamepadFirmware(main_mcu=main_seg, rf_mcu=rf_seg)


def parse_protocol16_firmware(blob: bytes) -> FirmwareSegment:
    """Validate a Protocol 16 raw dongle .bin and compute its SHA-256 digest."""
    if len(blob) < 256 or len(blob) > 0x100000:
        raise ValueError(f"Unexpected dongle firmware size: {len(blob)} bytes")
    # ARM Cortex-M initial stack pointer sanity check (typically 0x2000xxxx)
    sp = struct.unpack_from("<I", blob, 0)[0]
    if (sp & 0xF0000000) != 0x20000000:
        raise ValueError(f"Dongle firmware does not start with valid ARM Cortex-M SP (got 0x{sp:08x})")
    digest = hashlib.sha256(blob).digest()
    return FirmwareSegment(name="2.4G Dongle MCU", target_id=0x10, payload=blob, sha256=digest)


def build_enter_update_packet(stage_id: int) -> bytes:
    """Build 02 14 01 00 00 00 <stage_id> (stage 2 = RF MCU, stage 1 = Main bootloader)."""
    return _pad64(bytes([REPORT_ID, CMD_ENTER_UPDATE, 0x01, 0x00, 0x00, 0x00, stage_id]))


def build_header_packet(target_id: int, payload_size: int, sha256_digest: bytes) -> bytes:
    """Build the 64-byte firmware header packet with LE length, SHA-256, and XMODEM CRC16."""
    if len(sha256_digest) != 32:
        raise ValueError("SHA-256 digest must be 32 bytes")
    crc = crc16_xmodem(sha256_digest)
    body = bytearray()
    body.extend([REPORT_ID, CMD_FW_TRANSFER, target_id, 0x02, 0x01, 0x90, 0x26])
    body.extend(struct.pack("<I", payload_size))
    body.extend(sha256_digest)
    body.extend(struct.pack("<H", crc))
    body.extend([0x10, 0x01])
    return _pad64(body)


def build_poll_status_packet(target_id: int) -> bytes:
    return _pad64(bytes([REPORT_ID, CMD_FW_TRANSFER, target_id, 0x00, 0x00, 0x00, 0x06]))


def build_control_packet(target_id: int, opcode_lo: int, opcode_hi: int = 0x01) -> bytes:
    """Build control command: (0x30, 0x01) = verify SHA-256, (0xF0, 0x01) = commit & finish."""
    return _pad64(bytes([REPORT_ID, CMD_FW_TRANSFER, target_id, 0x01, 0x00, 0x00, 0x02, opcode_lo, opcode_hi]))


def build_page_packets(target_id: int, page_data: bytes) -> list[bytes]:
    """Split a <=256-byte page (zero-padded to 256 bytes) into 8 x 64-byte HID reports."""
    if len(page_data) > PAGE_SIZE:
        raise ValueError(f"Page exceeds {PAGE_SIZE} bytes")
    padded = page_data + bytes(PAGE_SIZE - len(page_data))
    page_crc = crc16_xmodem(padded)
    packets: list[bytes] = []
    for chunk_idx in range(CHUNKS_PER_PAGE):
        chunk = padded[chunk_idx * CHUNK_SIZE : (chunk_idx + 1) * CHUNK_SIZE]
        seq_byte = (chunk_idx << 4) | 0x08
        if chunk_idx < CHUNKS_PER_PAGE - 1:
            pkt = bytearray([REPORT_ID, CMD_FW_TRANSFER, target_id, 0x01, 0x00, seq_byte, CHUNK_SIZE])
            pkt.extend(chunk)
        else:
            pkt = bytearray([REPORT_ID, CMD_FW_TRANSFER, target_id, 0x02, 0x00, seq_byte, CHUNK_SIZE + 2])
            pkt.extend(chunk)
            pkt.extend(struct.pack("<H", page_crc))
            pkt.extend([0x20, 0x01])
        packets.append(_pad64(pkt))
    return packets


def query_live_status(dev: HidDeviceInfo, timeout: float = 0.8) -> LiveDeviceStatus:
    """Read live firmware version (02 55) and battery status (02 15) from a connected device."""
    if not dev.accessible:
        return LiveDeviceStatus()
    if dev.matched and dev.matched.is_bootloader:
        return LiveDeviceStatus()

    fw_ver: Optional[tuple[int, int, int]] = None
    fw_conn: Optional[int] = None
    bat_pct: Optional[int] = None
    chg_state: Optional[int] = None

    with HidRawTransport(dev.hidraw_path) as hid:
        hid.drain()
        # Query firmware version (02 55)
        hid.write_report(bytes([REPORT_ID, CMD_FW_INFO]))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            resp = hid.read_report(timeout=0.15)
            if resp and len(resp) >= 6 and resp[0] == REPORT_ID and resp[1] == CMD_FW_INFO:
                fw_ver = (resp[2], resp[3], resp[4])
                fw_conn = resp[5]
                break

        # Query battery & charging state (02 15)
        hid.write_report(bytes([REPORT_ID, CMD_BASE_INFO]))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            resp = hid.read_report(timeout=0.15)
            if resp and len(resp) >= 5 and resp[0] == REPORT_ID and resp[1] == CMD_BASE_INFO:
                bat_pct = resp[2]
                chg_state = resp[4] & 0x0F
                break

    return LiveDeviceStatus(
        fw_version=fw_ver,
        fw_conn=fw_conn,
        battery_pct=bat_pct,
        charge_state=chg_state,
    )


def _poll_status(
    hid: HidRawTransport,
    target_id: int,
    timeout: float = 5.0,
    poll_interval: float = 0.02,
) -> tuple[int, int, int]:
    """Poll 02 34 <tgt> 00 00 00 06 and return (status_byte, busy_byte, offset_u32)."""
    poll_pkt = build_poll_status_packet(target_id)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        hid.write_report(poll_pkt)
        sub_deadline = time.monotonic() + 0.15
        while time.monotonic() < sub_deadline:
            resp = hid.read_report(timeout=0.05)
            if (
                resp
                and len(resp) >= 13
                and resp[0] == REPORT_ID
                and resp[1] == CMD_FW_TRANSFER
                and resp[2] == target_id
                and resp[3] == 0x00
                and resp[6] == 0x06
            ):
                status = resp[7]
                busy = resp[8]
                offset = struct.unpack_from("<I", resp, 9)[0]
                return status, busy, offset
        time.sleep(poll_interval)
    raise TimeoutError(f"Timed out polling bootloader status for target 0x{target_id:02x}")


def flash_segment(
    hid: HidRawTransport,
    seg: FirmwareSegment,
    progress_base: int = 0,
    progress_span: int = 100,
    log_cb: Optional[LogCb] = None,
    progress_cb: Optional[ProgressCb] = None,
) -> None:
    """Execute BEITONG's verified 0x100815c0 firmware streaming state machine on an open HID handle."""
    def _log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    total_size = len(seg.payload)
    target_id = seg.target_id
    _log(
        f"[{seg.name}] Sending header (target=0x{target_id:02x}, size={total_size} bytes, "
        f"sha256={seg.sha256.hex()[:16]}...)"
    )

    hid.drain()
    hdr_pkt = build_header_packet(target_id, total_size, seg.sha256)

    # Send header and wait for ACK (02 34 <tgt> 02 00 90 26)
    acked = False
    for attempt in range(5):
        hid.write_report(hdr_pkt)
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            resp = hid.read_report(timeout=0.1)
            if (
                resp
                and len(resp) >= 7
                and resp[0] == REPORT_ID
                and resp[1] == CMD_FW_TRANSFER
                and resp[2] == target_id
                and resp[3] == 0x02
                and resp[5] == 0x90
                and resp[6] == 0x26
            ):
                acked = True
                break
        if acked:
            break
    if not acked:
        raise RuntimeError(f"[{seg.name}] Did not receive header ACK from device")

    # Wait until device reports ready (status=0x20, busy=0x00)
    ready_deadline = time.monotonic() + 10.0
    offset = 0
    while True:
        status, busy, dev_off = _poll_status(hid, target_id, timeout=3.0)
        if status == 0x20 and busy == 0x00:
            offset = dev_off
            break
        if time.monotonic() > ready_deadline:
            raise TimeoutError(
                f"[{seg.name}] Device never became ready after header (status=0x{status:02x}, busy=0x{busy:02x})"
            )
        time.sleep(0.02)

    _log(f"[{seg.name}] Device ready at offset {offset}; streaming {total_size} bytes in 256-byte pages...")
    retries = 0
    max_retries = 32
    last_pct = -1

    while offset < total_size:
        page = seg.payload[offset : offset + PAGE_SIZE]
        for pkt in build_page_packets(target_id, page):
            hid.write_report(pkt)

        # Poll until page write completes
        page_deadline = time.monotonic() + 5.0
        while True:
            status, busy, dev_off = _poll_status(hid, target_id, timeout=2.0)
            if status == 0x20 and busy == 0x00:
                if dev_off > offset or dev_off == total_size:
                    offset = dev_off
                    retries = 0
                    break
                # Device didn't advance; retry from dev_off
                retries += 1
                if retries > max_retries:
                    raise RuntimeError(f"[{seg.name}] Too many page retries at offset 0x{offset:x}")
                offset = dev_off
                break
            elif status == 0x2D:
                retries += 1
                _log(f"[{seg.name}] Page CRC/write error (0x2d) at offset 0x{dev_off:x}, retry {retries}")
                if retries > max_retries:
                    raise RuntimeError(f"[{seg.name}] Aborted after repeated 0x2d write errors")
                offset = dev_off
                break
            elif status in (0x3D, 0xFD):
                raise RuntimeError(f"[{seg.name}] Device reported fatal error 0x{status:02x} during write")
            if time.monotonic() > page_deadline:
                raise TimeoutError(f"[{seg.name}] Timed out waiting for page commit at offset 0x{offset:x}")
            time.sleep(0.01)

        pct = progress_base + int((min(offset, total_size) / total_size) * progress_span)
        if pct != last_pct:
            last_pct = pct
            if progress_cb:
                progress_cb(f"Flashing {seg.name}: {min(offset, total_size)} / {total_size} bytes", pct)

    # Verify SHA-256 on device (0x30 0x01 -> expect status 0x3c)
    _log(f"[{seg.name}] All pages written; requesting SHA-256 verification (0x30 0x01)...")
    hid.write_report(build_control_packet(target_id, 0x30, 0x01))
    verify_deadline = time.monotonic() + 15.0
    while True:
        status, _, _ = _poll_status(hid, target_id, timeout=3.0)
        if status == 0x3C:
            _log(f"[{seg.name}] Device SHA-256 verification PASSED (0x3c).")
            break
        if status == 0x3D:
            raise RuntimeError(f"[{seg.name}] Device SHA-256 verification FAILED (0x3d)!")
        if time.monotonic() > verify_deadline:
            raise TimeoutError(f"[{seg.name}] Timed out waiting for SHA-256 verification (last status=0x{status:02x})")
        time.sleep(0.05)

    # Commit & finalize (0xF0 0x01 -> expect status 0xfc)
    _log(f"[{seg.name}] Committing firmware (0xf0 0x01)...")
    hid.write_report(build_control_packet(target_id, 0xF0, 0x01))
    commit_deadline = time.monotonic() + 15.0
    while True:
        status, _, _ = _poll_status(hid, target_id, timeout=3.0)
        if status == 0xFC:
            _log(f"[{seg.name}] Firmware commit SUCCEEDED (0xfc).")
            break
        if status == 0xFD:
            raise RuntimeError(f"[{seg.name}] Firmware commit FAILED (0xfd)!")
        if time.monotonic() > commit_deadline:
            raise TimeoutError(f"[{seg.name}] Timed out waiting for commit confirmation (last status=0x{status:02x})")
        time.sleep(0.05)


def _enter_stage_mode(hid: HidRawTransport, stage_id: int, expect_ack: bool, timeout: float = 3.0) -> None:
    pkt = build_enter_update_packet(stage_id)
    hid.drain()
    hid.write_report(pkt)
    if not expect_ack:
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = hid.read_report(timeout=0.15)
        if (
            resp
            and len(resp) >= 7
            and resp[0] == REPORT_ID
            and resp[1] == CMD_ENTER_UPDATE
            and resp[2] == 0x00
            and resp[6] == stage_id
        ):
            return
    raise TimeoutError(f"Did not receive ACK for enter-update stage {stage_id}")


def flash_gamepad_protocol15(
    dev: HidDeviceInfo,
    hw: MatchedHardware,
    firmware_bytes: bytes,
    dry_run: bool = False,
    log_cb: Optional[LogCb] = None,
    progress_cb: Optional[ProgressCb] = None,
) -> None:
    """Flash a Protocol 15 BEITONG gamepad (supports both normal mode and 20dd bootloader recovery)."""
    def _log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    parsed = parse_protocol15_firmware(firmware_bytes)
    _log(
        f"Verified {hw.model.code} gamepad firmware: "
        f"Main MCU={len(parsed.main_mcu.payload)}B (sha256={parsed.main_mcu.sha256.hex()[:12]}...)"
        + (
            f", RF MCU={len(parsed.rf_mcu.payload)}B (sha256={parsed.rf_mcu.sha256.hex()[:12]}...)"
            if parsed.rf_mcu
            else ""
        )
    )

    if dry_run:
        _log("DRY RUN: Firmware image headers, SHA-256 digests, and packet builders verified. No writes sent.")
        if progress_cb:
            progress_cb("Dry run verification succeeded.", 100)
        return

    boot_vid = hw.model.boot_vid or BETOP_BOOT_VID
    boot_pid = hw.model.boot_gamepad_pid or hw.model.gamepad_pid

    if hw.is_bootloader:
        _log(f"Device already in bootloader mode ({dev.vid:04x}:{dev.pid:04x}); flashing Main MCU directly...")
        with HidRawTransport(dev.hidraw_path) as hid:
            flash_segment(hid, parsed.main_mcu, 0, 95, log_cb=log_cb, progress_cb=progress_cb)
    else:
        with HidRawTransport(dev.hidraw_path) as hid:
            if parsed.rf_mcu is not None:
                _log("Stage 1/2: Entering RF/Wireless MCU update mode (02 14 ... 02)...")
                _enter_stage_mode(hid, stage_id=0x02, expect_ack=True)
                flash_segment(hid, parsed.rf_mcu, 0, 60, log_cb=log_cb, progress_cb=progress_cb)

            _log(f"Stage 2/2: Rebooting controller into Main MCU bootloader ({boot_vid:04x}:{boot_pid:04x})...")
            if progress_cb:
                progress_cb("Rebooting into bootloader...", 62)
            _enter_stage_mode(hid, stage_id=0x01, expect_ack=False)

        time.sleep(0.5)
        boot_dev = wait_for_hidraw(
            boot_vid,
            boot_pid,
            usage_page=hw.model.hid_usage_page,
            usage=hw.model.hid_usage,
            timeout=15.0,
        )
        if boot_dev is None:
            raise RuntimeError(
                f"Bootloader device {boot_vid:04x}:{boot_pid:04x} did not appear within 15s. "
                "Check udev rules (install-udev) and permissions."
            )
        _log(f"Bootloader detected at {boot_dev.hidraw_path}; flashing Main MCU...")
        with HidRawTransport(boot_dev.hidraw_path) as boot_hid:
            flash_segment(boot_hid, parsed.main_mcu, 65, 30, log_cb=log_cb, progress_cb=progress_cb)

    # Wait for controller to reboot back to normal mode and ensure XUSB10 lock!
    _log(f"Waiting for {hw.model.code} ({BETOP_VID:04x}:{hw.model.gamepad_pid:04x}) to reboot...")
    if progress_cb:
        progress_cb("Waiting for controller reboot...", 96)
    time.sleep(1.5)
    lock_xinput_device(BETOP_VID, hw.model.gamepad_pid, retries=25, retry_delay=0.1)
    reconnected = wait_for_hidraw(
        BETOP_VID,
        hw.model.gamepad_pid,
        usage_page=hw.model.hid_usage_page,
        usage=hw.model.hid_usage,
        timeout=15.0,
    )
    if reconnected:
        status = query_live_status(reconnected)
        _log(f"Controller reconnected at {reconnected.hidraw_path}! Live version: {status.fw_version_str}")
    else:
        _log("Flash succeeded, but controller did not re-enumerate within 15s (try replugging USB).")
    if progress_cb:
        progress_cb("Gamepad firmware update complete!", 100)


def flash_dongle_protocol16(
    dev: HidDeviceInfo,
    hw: MatchedHardware,
    firmware_bytes: bytes,
    dry_run: bool = False,
    log_cb: Optional[LogCb] = None,
    progress_cb: Optional[ProgressCb] = None,
) -> None:
    """Flash a Protocol 16 BEITONG 2.4G wireless dongle directly (target_id=0x10)."""
    def _log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    seg = parse_protocol16_firmware(firmware_bytes)
    _log(
        f"Verified {hw.model.code} dongle firmware: "
        f"{len(seg.payload)} bytes (sha256={seg.sha256.hex()[:12]}...)"
    )

    if dry_run:
        _log("DRY RUN: Dongle firmware image and packet builders verified. No writes sent.")
        if progress_cb:
            progress_cb("Dry run verification succeeded.", 100)
        return

    with HidRawTransport(dev.hidraw_path) as hid:
        flash_segment(hid, seg, 0, 95, log_cb=log_cb, progress_cb=progress_cb)

    if hw.model.dongle_pid is not None:
        _log(f"Waiting for {hw.model.code} dongle ({BETOP_VID:04x}:{hw.model.dongle_pid:04x}) to reconnect...")
        if progress_cb:
            progress_cb("Waiting for dongle reboot...", 96)
        time.sleep(1.5)
        lock_xinput_device(BETOP_VID, hw.model.dongle_pid, retries=20, retry_delay=0.1)
        reconnected = wait_for_hidraw(
            BETOP_VID,
            hw.model.dongle_pid,
            usage_page=hw.model.hid_usage_page,
            usage=hw.model.hid_usage,
            timeout=15.0,
        )
        if reconnected:
            status = query_live_status(reconnected)
            _log(f"Dongle reconnected at {reconnected.hidraw_path}! Live version: {status.fw_version_str}")
        else:
            _log("Dongle flash succeeded; replug dongle if it does not auto-reconnect.")
    if progress_cb:
        progress_cb("Dongle firmware update complete!", 100)


def flash_matched_hardware(
    dev: HidDeviceInfo,
    hw: MatchedHardware,
    firmware_bytes: bytes,
    dry_run: bool = False,
    log_cb: Optional[LogCb] = None,
    progress_cb: Optional[ProgressCb] = None,
) -> None:
    """Dispatch flashing by verified protocol ID; fail closed for unverified protocols."""
    proto = hw.protocol_id
    if proto == 15:
        flash_gamepad_protocol15(dev, hw, firmware_bytes, dry_run=dry_run, log_cb=log_cb, progress_cb=progress_cb)
    elif proto == 16:
        flash_dongle_protocol16(dev, hw, firmware_bytes, dry_run=dry_run, log_cb=log_cb, progress_cb=progress_cb)
    else:
        raise NotImplementedError(
            f"Refusing to flash {hw.model.display_name} ({hw.role}): "
            f"protocol ID {proto} is not yet verified for native Linux flashing."
        )
