"""BEITONG (Betop) controller and 2.4G dongle USB model catalog.

Derived from BEITONG Game Hall's embedded device registry (20261202.node & 20261202.asar).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

BETOP_VID = 0x20BC
BETOP_BOOT_VID = 0x20DD

# Protocols explicitly verified and implemented for native Linux flashing.
SUPPORTED_FLASH_PROTOCOLS = frozenset({15, 16})


@dataclass(frozen=True)
class ModelSpec:
    code: str
    display_name: str
    cn_name: str
    gamepad_pid: int
    dongle_pid: Optional[int]
    boot_vid: Optional[int]
    boot_gamepad_pid: Optional[int]
    boot_dongle_pid: Optional[int]
    gamepad_proto: int
    dongle_proto: Optional[int]
    gamepad_fw: str
    gamepad_ver_file: str
    dongle_fw: Optional[str]
    dongle_ver_file: Optional[str]
    changelog_file: str
    hid_usage_page: int = 0x00FF
    hid_usage: int = 0x0003
    needs_xusb10_lock: bool = True

    @property
    def supports_gamepad_flash(self) -> bool:
        return self.gamepad_proto in SUPPORTED_FLASH_PROTOCOLS

    @property
    def supports_dongle_flash(self) -> bool:
        return self.dongle_proto in SUPPORTED_FLASH_PROTOCOLS


MODELS: tuple[ModelSpec, ...] = (
    # --- Verified native flash support (Protocols 15 & 16) ---
    ModelSpec(
        code="KP50B",
        display_name="BEITONG Kunpeng 50B (KP50B)",
        cn_name="北通鲲鹏50B",
        gamepad_pid=0x5133,
        dongle_pid=0x5134,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5133,
        boot_dongle_pid=0x5134,
        gamepad_proto=15,
        dongle_proto=16,
        gamepad_fw="KP50B_gamepad.bin",
        gamepad_ver_file="KP50B_gamepad_ver.dat",
        dongle_fw="KP50B_dongle.bin",
        dongle_ver_file="KP50B_dongle_ver.dat",
        changelog_file="KP50B_gamepad.txt",
    ),
    ModelSpec(
        code="KP50C",
        display_name="BEITONG Kunpeng 50C (KP50C)",
        cn_name="北通鲲鹏50C",
        gamepad_pid=0x5149,
        dongle_pid=0x514A,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5149,
        boot_dongle_pid=0x514A,
        gamepad_proto=15,
        dongle_proto=16,
        gamepad_fw="KP50C_gamepad.bin",
        gamepad_ver_file="KP50C_gamepad_ver.dat",
        dongle_fw="KP50C_dongle.bin",
        dongle_ver_file="KP50C_dongle_ver.dat",
        changelog_file="KP50C_gamepad.txt",
    ),
    ModelSpec(
        code="KP50D1",
        display_name="BEITONG Kunpeng 50D (KP50D1)",
        cn_name="北通鲲鹏50D",
        gamepad_pid=0x5150,
        dongle_pid=0x5151,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5150,
        boot_dongle_pid=0x5151,
        gamepad_proto=15,
        dongle_proto=16,
        gamepad_fw="KP50D1_gamepad.bin",
        gamepad_ver_file="KP50D1_gamepad_ver.dat",
        dongle_fw="KP50D1_dongle.bin",
        dongle_ver_file="KP50D1_dongle_ver.dat",
        changelog_file="KP50D1_gamepad.txt",
    ),
    ModelSpec(
        code="KP50D2",
        display_name="BEITONG Kunpeng 50D (KP50D2)",
        cn_name="北通鲲鹏50D",
        gamepad_pid=0x5152,
        dongle_pid=0x5153,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5152,
        boot_dongle_pid=0x5153,
        gamepad_proto=15,
        dongle_proto=16,
        gamepad_fw="KP50D2_gamepad.bin",
        gamepad_ver_file="KP50D2_gamepad_ver.dat",
        dongle_fw="KP50D2_dongle.bin",
        dongle_ver_file="KP50D2_dongle_ver.dat",
        changelog_file="KP50D2_gamepad.txt",
    ),
    ModelSpec(
        code="KP20",
        display_name="BEITONG Kunpeng 20 (KP20)",
        cn_name="北通鲲鹏20",
        gamepad_pid=0x5126,
        dongle_pid=0x5128,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5126,
        boot_dongle_pid=0x5128,
        gamepad_proto=15,
        dongle_proto=16,
        gamepad_fw="KP20_gamepad.bin",
        gamepad_ver_file="KP20_gamepad_ver.dat",
        dongle_fw="KP20_dongle.bin",
        dongle_ver_file="KP20_dongle_ver.dat",
        changelog_file="KP20_gamepad.txt",
    ),
    ModelSpec(
        code="KP40",
        display_name="BEITONG Kunpeng 40 (KP40)",
        cn_name="北通鲲鹏40",
        gamepad_pid=0x5125,
        dongle_pid=0x5127,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5125,
        boot_dongle_pid=0x5127,
        gamepad_proto=15,
        dongle_proto=16,
        gamepad_fw="KP40_gamepad.bin",
        gamepad_ver_file="KP40_gamepad_ver.dat",
        dongle_fw="KP40_dongle.bin",
        dongle_ver_file="KP40_dongle_ver.dat",
        changelog_file="KP40_gamepad.txt",
    ),
    # --- Recognized for detection & version check (fail-closed for flash until protocol verified) ---
    ModelSpec(
        code="KP40B",
        display_name="BEITONG Kunpeng 40B (KP40B)",
        cn_name="北通鲲鹏40B",
        gamepad_pid=0x5145,
        dongle_pid=0x5146,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5145,
        boot_dongle_pid=0x5146,
        gamepad_proto=17,
        dongle_proto=18,
        gamepad_fw="KP40B_gamepad.bin",
        gamepad_ver_file="KP40B_gamepad_ver.dat",
        dongle_fw="KP40B_dongle.bin",
        dongle_ver_file="KP40B_dongle_ver.dat",
        changelog_file="KP40B_gamepad.txt",
    ),
    ModelSpec(
        code="KP40B1",
        display_name="BEITONG Kunpeng 40B1 (KP40B1)",
        cn_name="北通鲲鹏40B1",
        gamepad_pid=0x5154,
        dongle_pid=0x5155,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5154,
        boot_dongle_pid=0x5155,
        gamepad_proto=17,
        dongle_proto=18,
        gamepad_fw="KP40B1_gamepad.bin",
        gamepad_ver_file="KP40B1_gamepad_ver.dat",
        dongle_fw="KP40B1_dongle.bin",
        dongle_ver_file="KP40B1_dongle_ver.dat",
        changelog_file="KP40B1_gamepad.txt",
    ),
    ModelSpec(
        code="KP40B1W",
        display_name="BEITONG Kunpeng 40B1W (KP40B1W)",
        cn_name="北通鲲鹏40B1W",
        gamepad_pid=0x515D,
        dongle_pid=0x515E,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x515D,
        boot_dongle_pid=0x515E,
        gamepad_proto=17,
        dongle_proto=18,
        gamepad_fw="KP40B1W_gamepad.bin",
        gamepad_ver_file="KP40B1W_gamepad_ver.dat",
        dongle_fw="KP40B1W_dongle.bin",
        dongle_ver_file="KP40B1W_dongle_ver.dat",
        changelog_file="KP40B1W_gamepad.txt",
    ),
    ModelSpec(
        code="KP40B2",
        display_name="BEITONG Kunpeng 40B2 (KP40B2)",
        cn_name="北通鲲鹏40B2",
        gamepad_pid=0x5169,
        dongle_pid=0x516A,
        boot_vid=BETOP_BOOT_VID,
        boot_gamepad_pid=0x5169,
        boot_dongle_pid=0x516A,
        gamepad_proto=17,
        dongle_proto=18,
        gamepad_fw="KP40B2_gamepad.bin",
        gamepad_ver_file="KP40B2_gamepad_ver.dat",
        dongle_fw="KP40B2_dongle.bin",
        dongle_ver_file="KP40B2_dongle_ver.dat",
        changelog_file="KP40B2_gamepad.txt",
    ),
    ModelSpec(
        code="KP20D",
        display_name="BEITONG Kunpeng 20D (KP20D)",
        cn_name="北通鲲鹏20D",
        gamepad_pid=0x5158,
        dongle_pid=0x5159,
        boot_vid=None,
        boot_gamepad_pid=None,
        boot_dongle_pid=None,
        gamepad_proto=21,
        dongle_proto=20,
        gamepad_fw="KP20D_gamepad.bin",
        gamepad_ver_file="KP20D_gamepad_ver.dat",
        dongle_fw="KP20D_dongle.bin",
        dongle_ver_file="KP20D_dongle_ver.dat",
        changelog_file="KP20D_gamepad.txt",
    ),
    ModelSpec(
        code="KP20DL",
        display_name="BEITONG Kunpeng 20DL (KP20DL)",
        cn_name="北通鲲鹏20DL",
        gamepad_pid=0x516F,
        dongle_pid=0x5170,
        boot_vid=None,
        boot_gamepad_pid=None,
        boot_dongle_pid=None,
        gamepad_proto=21,
        dongle_proto=20,
        gamepad_fw="KP20DL_gamepad.bin",
        gamepad_ver_file="KP20DL_gamepad_ver.dat",
        dongle_fw="KP20DL_dongle.bin",
        dongle_ver_file="KP20DL_dongle_ver.dat",
        changelog_file="KP20DL_gamepad.txt",
    ),
    ModelSpec(
        code="KP20EB",
        display_name="BEITONG Kunpeng 20EB (KP20EB)",
        cn_name="北通鲲鹏20EB",
        gamepad_pid=0x5190,
        dongle_pid=0x5191,
        boot_vid=None,
        boot_gamepad_pid=None,
        boot_dongle_pid=None,
        gamepad_proto=21,
        dongle_proto=20,
        gamepad_fw="KP20EB_gamepad.bin",
        gamepad_ver_file="KP20EB_gamepad_ver.dat",
        dongle_fw="KP20EB_dongle.bin",
        dongle_ver_file="KP20EB_dongle_ver.dat",
        changelog_file="KP20EB_gamepad.txt",
    ),
    ModelSpec(
        code="KP40D",
        display_name="BEITONG Kunpeng 40D (KP40D)",
        cn_name="北通鲲鹏40D",
        gamepad_pid=0x515B,
        dongle_pid=0x515C,
        boot_vid=None,
        boot_gamepad_pid=None,
        boot_dongle_pid=None,
        gamepad_proto=21,
        dongle_proto=20,
        gamepad_fw="KP40D_gamepad.bin",
        gamepad_ver_file="KP40D_gamepad_ver.dat",
        dongle_fw="KP40D_dongle.bin",
        dongle_ver_file="KP40D_dongle_ver.dat",
        changelog_file="KP40D_gamepad.txt",
    ),
    ModelSpec(
        code="KP40E",
        display_name="BEITONG Kunpeng 40E (KP40E)",
        cn_name="北通鲲鹏40E",
        gamepad_pid=0x5194,
        dongle_pid=0x5195,
        boot_vid=None,
        boot_gamepad_pid=None,
        boot_dongle_pid=None,
        gamepad_proto=21,
        dongle_proto=20,
        gamepad_fw="KP40E_gamepad.bin",
        gamepad_ver_file="KP40E_gamepad_ver.dat",
        dongle_fw="KP40E_dongle.bin",
        dongle_ver_file="KP40E_dongle_ver.dat",
        changelog_file="KP40E_gamepad.txt",
    ),
    ModelSpec(
        code="KP70",
        display_name="BEITONG Kunpeng 70 (KP70)",
        cn_name="北通鲲鹏70",
        gamepad_pid=0x512F,
        dongle_pid=0x5130,
        boot_vid=None,
        boot_gamepad_pid=None,
        boot_dongle_pid=None,
        gamepad_proto=19,
        dongle_proto=20,
        gamepad_fw="KP70_gamepad.bin",
        gamepad_ver_file="KP70_gamepad_ver.dat",
        dongle_fw="KP70_dongle.bin",
        dongle_ver_file="KP70_dongle_ver.dat",
        changelog_file="KP70_gamepad.txt",
    ),
    ModelSpec(
        code="KP70A1",
        display_name="BEITONG Kunpeng 70 Special Edition (KP70A1)",
        cn_name="北通鲲鹏70 新春版",
        gamepad_pid=0x516D,
        dongle_pid=0x516E,
        boot_vid=None,
        boot_gamepad_pid=None,
        boot_dongle_pid=None,
        gamepad_proto=19,
        dongle_proto=20,
        gamepad_fw="KP70A1_gamepad.bin",
        gamepad_ver_file="KP70A1_gamepad_ver.dat",
        dongle_fw="KP70A1_dongle.bin",
        dongle_ver_file="KP70A1_dongle_ver.dat",
        changelog_file="KP70A1_gamepad.txt",
    ),
    ModelSpec(
        code="KP70C",
        display_name="BEITONG Kunpeng 70C (KP70C)",
        cn_name="北通鲲鹏70C",
        gamepad_pid=0x5173,
        dongle_pid=0x5174,
        boot_vid=None,
        boot_gamepad_pid=None,
        boot_dongle_pid=None,
        gamepad_proto=19,
        dongle_proto=20,
        gamepad_fw="KP70C_gamepad.bin",
        gamepad_ver_file="KP70C_gamepad_ver.dat",
        dongle_fw="KP70C_dongle.bin",
        dongle_ver_file="KP70C_dongle_ver.dat",
        changelog_file="KP70C_gamepad.txt",
    ),
)


@dataclass(frozen=True)
class MatchedHardware:
    model: ModelSpec
    role: str  # "gamepad", "dongle", "gamepad_bootloader", "dongle_bootloader"
    vid: int
    pid: int

    @property
    def is_bootloader(self) -> bool:
        return self.role.endswith("_bootloader")

    @property
    def is_dongle(self) -> bool:
        return self.role.startswith("dongle")

    @property
    def target_kind(self) -> str:
        return "dongle" if self.is_dongle else "gamepad"

    @property
    def firmware_filename(self) -> Optional[str]:
        return self.model.dongle_fw if self.is_dongle else self.model.gamepad_fw

    @property
    def version_filename(self) -> Optional[str]:
        return self.model.dongle_ver_file if self.is_dongle else self.model.gamepad_ver_file

    @property
    def protocol_id(self) -> Optional[int]:
        return self.model.dongle_proto if self.is_dongle else self.model.gamepad_proto

    @property
    def can_flash_natively(self) -> bool:
        return self.protocol_id in SUPPORTED_FLASH_PROTOCOLS


def match_usb_id(vid: int, pid: int) -> Optional[MatchedHardware]:
    for m in MODELS:
        if vid == BETOP_VID and pid == m.gamepad_pid:
            return MatchedHardware(model=m, role="gamepad", vid=vid, pid=pid)
        if vid == BETOP_VID and m.dongle_pid is not None and pid == m.dongle_pid:
            return MatchedHardware(model=m, role="dongle", vid=vid, pid=pid)
        if m.boot_vid is not None and vid == m.boot_vid:
            if m.boot_gamepad_pid is not None and pid == m.boot_gamepad_pid:
                return MatchedHardware(model=m, role="gamepad_bootloader", vid=vid, pid=pid)
            if m.boot_dongle_pid is not None and pid == m.boot_dongle_pid:
                return MatchedHardware(model=m, role="dongle_bootloader", vid=vid, pid=pid)
    return None


def get_model_by_code(code: str) -> Optional[ModelSpec]:
    needle = code.strip().upper()
    for m in MODELS:
        if m.code.upper() == needle:
            return m
    return None


def all_xusb10_pids() -> tuple[int, ...]:
    pids: list[int] = []
    for m in MODELS:
        if m.needs_xusb10_lock:
            pids.append(m.gamepad_pid)
            if m.dongle_pid is not None:
                pids.append(m.dongle_pid)
    return tuple(sorted(set(pids)))
