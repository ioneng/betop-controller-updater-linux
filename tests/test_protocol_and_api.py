"""Comprehensive verification suite for betop_updater.

Includes bit-for-bit packet verification against a real captured KP50B flash session.
"""
from __future__ import annotations

import hashlib
import os
import pathlib
import re
import unittest

from betop_updater.catalog import BETOP_BOOT_VID, BETOP_VID, match_usb_id
from betop_updater.cloud import build_signed_url, decrypt_response, encrypt_token, parse_version_str
from betop_updater.hid_transport import HidDeviceInfo, parse_hid_top_usages
from betop_updater.protocol_kp import (
    PAGE_SIZE,
    build_control_packet,
    build_enter_update_packet,
    build_header_packet,
    build_page_packets,
    crc16_xmodem,
    flash_matched_hardware,
    parse_protocol15_firmware,
    parse_protocol16_firmware,
)
from betop_updater.udev_setup import render_udev_rules

KP50B_GAMEPAD_BIN = pathlib.Path(
    os.environ.get("BETOP_KP50B_GAMEPAD_BIN", "")
) if os.environ.get("BETOP_KP50B_GAMEPAD_BIN") else pathlib.Path("__missing_kp50b_gamepad.bin")
KP50B_DONGLE_BIN = pathlib.Path(
    os.environ.get("BETOP_KP50B_DONGLE_BIN", "")
) if os.environ.get("BETOP_KP50B_DONGLE_BIN") else pathlib.Path("__missing_kp50b_dongle.bin")
CAPTURED_FLASH_LOG = pathlib.Path(
    os.environ.get("BETOP_KP50B_CAPTURE_LOG", "")
) if os.environ.get("BETOP_KP50B_CAPTURE_LOG") else pathlib.Path("__missing_kp50b_capture.log")


class TestCloudCryptoAndSigning(unittest.TestCase):
    def test_des_cbc_roundtrip(self) -> None:
        sample = "3||10.0.19045||WIN10||127.0.0.1||2991||1252||linux||32||||||00-11-22-33-44-55||zh-cn||||||"
        enc = encrypt_token(sample)
        dec = decrypt_response(enc)
        self.assertEqual(dec, sample)

    def test_signed_url_deterministic_format(self) -> None:
        token = "3||10.0.19045||WIN10||127.0.0.1||2991||1252||linux||32||||||00-11-22-33-44-55||zh-cn||||||"
        url = build_signed_url("activate", "pc_joyu", token, ts=1796913561)
        self.assertIn("appid=pc_joyu", url)
        self.assertIn("ts=1796913561", url)
        self.assertIn("sign=f303b95f3d9988edb79927d26f6c9302", url)
        # Re-calling with identical inputs produces identical signature
        url2 = build_signed_url("activate", "pc_joyu", token, ts=1796913561)
        self.assertEqual(url, url2)

    def test_version_parsing(self) -> None:
        self.assertEqual(parse_version_str("1.1.0"), (1, 1, 0))
        self.assertGreater(parse_version_str("1.1.0"), parse_version_str("1.0.3"))


class TestCatalogAndHidParser(unittest.TestCase):
    def test_kp50b_usb_matching(self) -> None:
        gp = match_usb_id(BETOP_VID, 0x5133)
        self.assertIsNotNone(gp)
        assert gp is not None
        self.assertEqual(gp.model.code, "KP50B")
        self.assertEqual(gp.role, "gamepad")
        self.assertEqual(gp.protocol_id, 15)
        self.assertTrue(gp.can_flash_natively)

        dg = match_usb_id(BETOP_VID, 0x5134)
        self.assertIsNotNone(dg)
        assert dg is not None
        self.assertEqual(dg.role, "dongle")
        self.assertEqual(dg.protocol_id, 16)
        self.assertTrue(dg.can_flash_natively)

        boot = match_usb_id(BETOP_BOOT_VID, 0x5133)
        self.assertIsNotNone(boot)
        assert boot is not None
        self.assertTrue(boot.is_bootloader)
        self.assertTrue(boot.can_flash_natively)

    def test_unverified_protocol_fails_closed(self) -> None:
        kp70 = match_usb_id(BETOP_VID, 0x512F)
        self.assertIsNotNone(kp70)
        assert kp70 is not None
        self.assertFalse(kp70.can_flash_natively)
        dummy_dev = HidDeviceInfo(
            hidraw_path="/dev/null",
            sysfs_path="",
            vid=BETOP_VID,
            pid=0x512F,
            product_name="KP70",
            phys="",
            usage_pairs=((0x00FF, 0x0003),),
            accessible=True,
            matched=kp70,
        )
        with self.assertRaises(NotImplementedError):
            flash_matched_hardware(dummy_dev, kp70, b"\x00" * 512, dry_run=True)

    def test_kp50b_report_descriptor_parsing(self) -> None:
        # Exact 102-byte report descriptor captured from KP50B hidraw14
        rdesc = bytes.fromhex(
            "05010906a1018501050719e029e715002501750195088102810119002aff0015"
            "0026ff007508950681000508190129031500250175019503910295059101c005"
            "ff0903a101850219012902150026ff007508953f810219012902150026ff0075"
            "08953f9102c0"
        )
        self.assertEqual(parse_hid_top_usages(rdesc), ((0x0001, 0x0006), (0x00FF, 0x0003)))

    def test_udev_rules_include_kp50b_and_bootloader(self) -> None:
        rules = render_udev_rules()
        self.assertIn("20bc", rules)
        self.assertIn("20dd", rules)
        self.assertIn("5133", rules)
        self.assertIn("5134", rules)


class TestProtocol15And16BitForBit(unittest.TestCase):
    def test_protocol16_dongle_firmware(self) -> None:
        if not KP50B_DONGLE_BIN.exists():
            self.skipTest("KP50B_dongle.bin not present on host")
        blob = KP50B_DONGLE_BIN.read_bytes()
        seg = parse_protocol16_firmware(blob)
        self.assertEqual(seg.target_id, 0x10)
        self.assertEqual(len(seg.payload), 166144)
        hdr = build_header_packet(seg.target_id, len(seg.payload), seg.sha256)
        self.assertEqual(hdr[:7], bytes([0x02, 0x34, 0x10, 0x02, 0x01, 0x90, 0x26]))
        self.assertEqual(hdr[45:47], bytes([0x10, 0x01]))
        pages = build_page_packets(seg.target_id, seg.payload[:PAGE_SIZE])
        self.assertEqual(len(pages), 8)
        self.assertEqual(pages[0][:7], bytes([0x02, 0x34, 0x10, 0x01, 0x00, 0x08, 0x20]))
        self.assertEqual(pages[7][:7], bytes([0x02, 0x34, 0x10, 0x02, 0x00, 0x78, 0x22]))

    def test_protocol15_matches_real_captured_kp50b_flash_bit_for_bit(self) -> None:
        if not KP50B_GAMEPAD_BIN.exists() or not CAPTURED_FLASH_LOG.exists():
            self.skipTest("Captured flash log or KP50B_gamepad.bin not present")

        parsed = parse_protocol15_firmware(KP50B_GAMEPAD_BIN.read_bytes())
        self.assertIsNotNone(parsed.rf_mcu)
        assert parsed.rf_mcu is not None

        # Filter strictly to HID dispatch thread lines so concurrent Wine threads cannot interleave hex dumps
        lines = [
            line
            for line in CAPTURED_FLASH_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
            if "trace:hid:hid_internal_dispatch" in line
        ]
        out_stage1_hdr: list[bytes] = []
        out_stage1_data: list[bytes] = []
        out_stage2_hdr: list[bytes] = []
        out_stage2_data: list[bytes] = []

        i = 0
        while i < len(lines):
            if "write output report id 2 length 64:" in lines[i]:
                hx = []
                for j in range(1, 5):
                    if i + j < len(lines):
                        m = re.search(r"000000[0-3]0\s+([0-9a-f ]+)", lines[i + j])
                        if m:
                            hx.append(m.group(1).strip())
                if len(hx) == 4:
                    pkt = bytes.fromhex(" ".join(hx))
                    if pkt[:7] == bytes([0x02, 0x34, 0x02, 0x02, 0x01, 0x90, 0x26]):
                        out_stage1_hdr.append(pkt)
                    elif pkt[:3] == bytes([0x02, 0x34, 0x02]) and pkt[3] in (1, 2) and pkt[6] in (0x20, 0x22):
                        out_stage1_data.append(pkt)
                    elif pkt[:7] == bytes([0x02, 0x34, 0x01, 0x02, 0x01, 0x90, 0x26]):
                        out_stage2_hdr.append(pkt)
                    elif pkt[:3] == bytes([0x02, 0x34, 0x01]) and pkt[3] in (1, 2) and pkt[6] in (0x20, 0x22):
                        out_stage2_data.append(pkt)
                i += 4
            i += 1

        # 1. Verify Stage 1 (RF MCU, target 0x02) header + ALL 937 pages bit-for-bit (deduplicating bus retries)
        expected_s1_hdr = build_header_packet(0x02, len(parsed.rf_mcu.payload), parsed.rf_mcu.sha256)
        self.assertGreaterEqual(len(out_stage1_hdr), 1)
        self.assertEqual(expected_s1_hdr, out_stage1_hdr[0])

        self.assertEqual(len(out_stage1_data) % 8, 0)
        cap_s1_pages: list[tuple[bytes, ...]] = []
        for k in range(0, len(out_stage1_data), 8):
            pg = tuple(out_stage1_data[k : k + 8])
            if not cap_s1_pages or pg != cap_s1_pages[-1]:
                cap_s1_pages.append(pg)
        gen_s1_pages = [
            tuple(build_page_packets(0x02, parsed.rf_mcu.payload[off : off + PAGE_SIZE]))
            for off in range(0, len(parsed.rf_mcu.payload), PAGE_SIZE)
        ]
        self.assertEqual(len(gen_s1_pages), len(cap_s1_pages))
        self.assertEqual(gen_s1_pages, cap_s1_pages)

        # 2. Verify Stage 2 (Main MCU, target 0x01) header + ALL 3184 packets bit-for-bit!
        expected_s2_hdr = build_header_packet(0x01, len(parsed.main_mcu.payload), parsed.main_mcu.sha256)
        self.assertGreaterEqual(len(out_stage2_hdr), 1)
        self.assertEqual(expected_s2_hdr, out_stage2_hdr[0])

        gen_s2_data: list[bytes] = []
        for off in range(0, len(parsed.main_mcu.payload), PAGE_SIZE):
            gen_s2_data.extend(build_page_packets(0x01, parsed.main_mcu.payload[off : off + PAGE_SIZE]))
        self.assertEqual(gen_s2_data, out_stage2_data)

        # 3. Verify enter-update & control packets
        self.assertEqual(build_enter_update_packet(2)[:7], bytes.fromhex("02140100000002"))
        self.assertEqual(build_enter_update_packet(1)[:7], bytes.fromhex("02140100000001"))
        self.assertEqual(build_control_packet(1, 0x30, 0x01)[:9], bytes.fromhex("023401010000023001"))
        self.assertEqual(build_control_packet(1, 0xF0, 0x01)[:9], bytes.fromhex("02340101000002f001"))


if __name__ == "__main__":
    unittest.main()
