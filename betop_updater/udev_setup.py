"""Generate and install Linux udev rules + universal BEITONG XUSB10 XInput lock helper."""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import tempfile

from .catalog import BETOP_BOOT_VID, BETOP_VID, all_xusb10_pids

UDEV_RULE_PATH = pathlib.Path("/etc/udev/rules.d/99-beitong-updater.rules")
LOCK_SCRIPT_PATH = pathlib.Path("/usr/local/bin/betop-xinput-lock.py")

LOCK_SCRIPT_CONTENT = r'''#!/usr/bin/env python3
"""Universal BEITONG KP-series Microsoft OS Descriptor (XUSB10) XInput lock helper."""
import ctypes
import os
import struct
import sys
import time

LOG_PATH = "/tmp/betop-xinput-lock.log"
VID = 0x20BC


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{os.getpid()}] {msg}\n"
    try:
        fd = os.open(LOG_PATH, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o666)
        with os.fdopen(fd, "w") as f:
            f.write(line)
        try:
            os.chmod(LOG_PATH, 0o666)
        except OSError:
            pass
    except OSError:
        pass


def main() -> int:
    if len(sys.argv) < 2:
        return 1
    try:
        pid = int(sys.argv[1], 16)
    except ValueError:
        return 1

    lib = ctypes.CDLL("libusb-1.0.so.0")
    lib.libusb_init.argtypes = [ctypes.c_void_p]
    lib.libusb_init.restype = ctypes.c_int
    lib.libusb_exit.argtypes = [ctypes.c_void_p]
    lib.libusb_exit.restype = None
    lib.libusb_open_device_with_vid_pid.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16]
    lib.libusb_open_device_with_vid_pid.restype = ctypes.c_void_p
    lib.libusb_close.argtypes = [ctypes.c_void_p]
    lib.libusb_close.restype = None
    lib.libusb_control_transfer.argtypes = [
        ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8,
        ctypes.c_uint16, ctypes.c_uint16, ctypes.c_void_p,
        ctypes.c_uint16, ctypes.c_uint,
    ]
    lib.libusb_control_transfer.restype = ctypes.c_int

    ctx = ctypes.c_void_p()
    if lib.libusb_init(ctypes.byref(ctx)) != 0:
        return 1
    try:
        handle = None
        for _ in range(25):
            handle = lib.libusb_open_device_with_vid_pid(ctx, VID, pid)
            if handle:
                break
            time.sleep(0.02)
        if not handle:
            log(f"20bc:{pid:04x} not found")
            return 2
        try:
            os_str = (ctypes.c_ubyte * 64)()
            n = lib.libusb_control_transfer(handle, 0x80, 0x06, 0x03EE, 0x0000, os_str, 18, 250)
            raw_os = bytes(os_str[: max(0, n)])
            vc = raw_os[16] if (n >= 17 and raw_os[2:16] == b"M\x00S\x00F\x00T\x001\x000\x000\x00") else 0xEE
            hdr = (ctypes.c_ubyte * 16)()
            n1 = lib.libusb_control_transfer(handle, 0xC0, vc, 0x0000, 0x0004, hdr, 16, 250)
            total_len = max(16, min(struct.unpack_from("<I", bytes(hdr[:4]), 0)[0], 256)) if n1 >= 4 else 40
            full = (ctypes.c_ubyte * total_len)()
            n2 = lib.libusb_control_transfer(handle, 0xC0, vc, 0x0000, 0x0004, full, total_len, 250)
            prop = (ctypes.c_ubyte * 10)()
            lib.libusb_control_transfer(handle, 0xC1, vc, 0x0000, 0x0005, prop, 10, 150)
            log(f"20bc:{pid:04x} vc=0x{vc:02x} compat_len={n2}")
        finally:
            lib.libusb_close(handle)
    finally:
        lib.libusb_exit(ctx)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def render_udev_rules() -> str:
    lines = [
        "# BEITONG (Betop) Linux Firmware Updater - USB/HID permissions & XUSB10 XInput mode lock",
        f'ACTION=="add|change", SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", ATTR{{idVendor}}=="{BETOP_VID:04x}", MODE="0666", TAG+="uaccess"',
        f'ACTION=="add|change", SUBSYSTEM=="hidraw", ATTRS{{idVendor}}=="{BETOP_VID:04x}", MODE="0666", TAG+="uaccess"',
        f'ACTION=="add|change", SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", ATTR{{idVendor}}=="{BETOP_BOOT_VID:04x}", MODE="0666", TAG+="uaccess"',
        f'ACTION=="add|change", SUBSYSTEM=="hidraw", ATTRS{{idVendor}}=="{BETOP_BOOT_VID:04x}", MODE="0666", TAG+="uaccess"',
        "",
        "# Lock BEITONG KP-series controllers into XInput mode via MS OS Descriptor (XUSB10) handshake",
    ]
    pid_pattern = "|".join(f"{pid:04x}" for pid in all_xusb10_pids())
    lines.append(
        f'ACTION=="add", SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", '
        f'ATTR{{idVendor}}=="{BETOP_VID:04x}", ATTR{{idProduct}}=="{pid_pattern}", '
        f'RUN+="{LOCK_SCRIPT_PATH} $attr{{idProduct}}"'
    )
    lines.append("")
    return "\n".join(lines)


def is_udev_installed() -> bool:
    return UDEV_RULE_PATH.exists() and LOCK_SCRIPT_PATH.exists()


def install_udev_rules(use_pkexec: bool = False) -> tuple[bool, str]:
    """Install udev rules and XUSB10 lock helper via pkexec (GUI) or sudo (CLI)."""
    elevator = "pkexec" if use_pkexec else "sudo"
    elevator_bin = shutil.which(elevator)
    if not elevator_bin:
        return False, f"Privilege helper '{elevator}' not found."

    with tempfile.TemporaryDirectory(prefix="betop_udev_") as tmp:
        tmp_path = pathlib.Path(tmp)
        script_tmp = tmp_path / "betop-xinput-lock.py"
        rule_tmp = tmp_path / "99-beitong-updater.rules"
        install_sh = tmp_path / "install.sh"

        script_tmp.write_text(LOCK_SCRIPT_CONTENT, encoding="utf-8")
        rule_tmp.write_text(render_udev_rules(), encoding="utf-8")
        install_sh.write_text(
            "#!/bin/sh\nset -e\n"
            f'install -m 0755 "{script_tmp}" "{LOCK_SCRIPT_PATH}"\n'
            f'install -m 0644 "{rule_tmp}" "{UDEV_RULE_PATH}"\n'
            "udevadm control --reload-rules\n"
            "udevadm trigger --subsystem-match=hidraw --subsystem-match=usb\n",
            encoding="utf-8",
        )
        install_sh.chmod(0o755)

        res = subprocess.run([elevator_bin, str(install_sh)], capture_output=True, text=True)
        if res.returncode != 0:
            err = (res.stderr or res.stdout or f"exit code {res.returncode}").strip()
            return False, f"Failed to install udev rules: {err}"

    return True, f"Installed {UDEV_RULE_PATH} and {LOCK_SCRIPT_PATH}, and reloaded udev."
