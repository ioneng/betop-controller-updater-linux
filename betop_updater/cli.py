"""Command-line interface (and GUI entry point) for betop-fw-updater."""
from __future__ import annotations

import argparse
import pathlib
import sys
from typing import Optional

from . import __version__
from .catalog import MODELS, SUPPORTED_FLASH_PROTOCOLS
from .cloud import FirmwareRepository, check_remote_packages
from .hid_transport import HidDeviceInfo, detect_switch_fallback, scan_betop_hidraw_devices
from .protocol_kp import (
    flash_matched_hardware,
    parse_protocol15_firmware,
    parse_protocol16_firmware,
    query_live_status,
)
from .udev_setup import install_udev_rules, is_udev_installed
from .xinput_lock import lock_all_connected_xinput


def _make_repo(args: argparse.Namespace) -> FirmwareRepository:
    cache_dir = pathlib.Path(args.cache_dir).expanduser() if getattr(args, "cache_dir", None) else None
    fw_dir = pathlib.Path(args.fw_dir).expanduser() if getattr(args, "fw_dir", None) else None
    if cache_dir is not None:
        return FirmwareRepository(cache_dir=cache_dir, extra_fw_dir=fw_dir)
    return FirmwareRepository(extra_fw_dir=fw_dir)


def _cmd_models(_args: argparse.Namespace) -> int:
    print(f"{'Code':<8} {'Gamepad PID':<12} {'Dongle PID':<11} {'Proto (G/D)':<12} {'Native Flash':<14} Name")
    print("-" * 82)
    for m in MODELS:
        dg_pid = f"20bc:{m.dongle_pid:04x}" if m.dongle_pid else "-"
        protos = f"{m.gamepad_proto}/{m.dongle_proto if m.dongle_proto is not None else '-'}"
        flash = "YES" if m.supports_gamepad_flash else "read-only"
        print(f"{m.code:<8} 20bc:{m.gamepad_pid:04x}  {dg_pid:<11} {protos:<12} {flash:<14} {m.display_name}")
    return 0


def _cmd_lock_xinput(_args: argparse.Namespace) -> int:
    results = lock_all_connected_xinput()
    if not results:
        print("No openable BEITONG KP-series USB devices found (ensure device is plugged in and udev rules are installed).")
        return 1
    for r in results:
        print(f"Locked {r.vid:04x}:{r.pid:04x} -> {r.detail}")
    return 0


def _cmd_install_udev(args: argparse.Namespace) -> int:
    ok, msg = install_udev_rules(use_pkexec=bool(getattr(args, "pkexec", False)))
    print(msg)
    return 0 if ok else 1


def _select_primary_devices() -> list[HidDeviceInfo]:
    """Deduplicate hidraw nodes per physical VID:PID, preferring vendor usage 00FF:0003."""
    devices = scan_betop_hidraw_devices()
    chosen: dict[tuple[int, int, str], HidDeviceInfo] = {}
    for d in devices:
        key = (d.vid, d.pid, d.phys)
        if key not in chosen or (d.has_betop_vendor_usage and not chosen[key].has_betop_vendor_usage):
            chosen[key] = d
    return list(chosen.values())


def _cmd_status(args: argparse.Namespace) -> int:
    repo = _make_repo(args)
    switch_hits = detect_switch_fallback()
    if switch_hits:
        print("WARNING: BEITONG controller detected in Nintendo Switch fallback mode (057e:2009):")
        for path, name in switch_hits:
            print(f"  - {name} ({path})")
        print("  Install udev rules (`betop-fw-updater install-udev`) and replug USB to lock XInput mode.\n")

    devs = _select_primary_devices()
    if not devs:
        print("No BEITONG controllers or dongles detected.")
        if not is_udev_installed():
            print("Tip: Run `betop-fw-updater install-udev` so Linux grants hidraw permissions & locks XInput mode.")
        return 0

    for d in devs:
        hw = d.matched
        if not hw:
            print(f"Unknown BEITONG USB HID: {d.vid:04x}:{d.pid:04x} ({d.product_name}) at {d.hidraw_path}")
            continue
        live = query_live_status(d) if (d.accessible and not hw.is_bootloader) else None
        local_fw = repo.get_firmware_for_hardware(hw)
        print(f"Device: {hw.model.display_name} [{hw.role}]")
        print(f"  USB ID       : {d.vid:04x}:{d.pid:04x} ({d.hidraw_path}, accessible={d.accessible})")
        print(f"  Flash support: {'Native (proto ' + str(hw.protocol_id) + ')' if hw.can_flash_natively else 'Read-only (proto ' + str(hw.protocol_id) + ')'}")
        if hw.is_bootloader:
            print("  Live status  : IN BOOTLOADER RECOVERY MODE")
        elif live:
            bat = f", battery={live.battery_pct}%" if live.battery_pct is not None else ""
            print(f"  Installed FW : {live.fw_version_str}{bat}")
        if local_fw:
            status_note = ""
            if live and live.fw_version is not None:
                if local_fw.version_tuple > live.fw_version:
                    status_note = " (UPDATE AVAILABLE)"
                elif local_fw.version_tuple == live.fw_version:
                    status_note = " (up to date)"
            print(f"  Cached FW    : {local_fw.version_str}{status_note} [{local_fw.bin_path}]")
        else:
            print("  Cached FW    : Not downloaded yet (run `betop-fw-updater sync`)")
        print()
    return 0


def _cmd_check(_args: argparse.Namespace) -> int:
    print("Querying BEITONG servers (api.betopfun.com)...")
    remote = check_remote_packages()
    for appid, pkg in remote.items():
        print(f"[{appid}]")
        print(f"  Package ver : {pkg.update_app_ver} (app {pkg.app_ver})")
        print(f"  Download URL: {pkg.download_url} (~{pkg.size_mb} MB)")
        if pkg.changelog:
            print(f"  Notes       : {pkg.changelog}")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    repo = _make_repo(args)

    def _prog(msg: str, pct: int) -> None:
        print(f"[{pct:3d}%] {msg}")

    repo.sync_from_server(
        force=bool(args.force),
        include_base_resources=bool(args.include_resources),
        progress_cb=_prog,
    )
    print(f"Firmware files cached in: {repo.fw_dir}")
    return 0


def _cmd_update(args: argparse.Namespace) -> int:
    repo = _make_repo(args)
    if args.sync:
        repo.sync_from_server(progress_cb=lambda m, p: print(f"[{p:3d}%] {m}"))

    devs = _select_primary_devices()
    if not devs:
        print("No BEITONG controllers or dongles detected.")
        return 1

    target_filter: str = args.target  # "auto", "gamepad", "dongle", "all"
    selected: list[HidDeviceInfo] = []
    for d in devs:
        if not d.matched:
            continue
        if target_filter in ("auto", "all"):
            selected.append(d)
        elif target_filter == d.matched.target_kind:
            selected.append(d)

    if not selected:
        print(f"No connected BEITONG device matching target '{target_filter}'.")
        return 1

    for d in selected:
        hw = d.matched
        assert hw is not None
        if not d.accessible:
            print(f"ERROR: Cannot access {d.hidraw_path}. Run `betop-fw-updater install-udev` first.")
            return 1
        if not hw.can_flash_natively:
            print(
                f"SKIP: {hw.model.display_name} ({hw.role}) uses protocol {hw.protocol_id}, "
                f"which is not in verified protocols {sorted(SUPPORTED_FLASH_PROTOCOLS)}."
            )
            continue

        if args.bin:
            bin_path = pathlib.Path(args.bin).expanduser()
            if not bin_path.exists():
                print(f"ERROR: Firmware file not found: {bin_path}")
                return 1
            target_ver_str = f"local file ({bin_path.name})"
            target_ver_tuple: Optional[tuple[int, int, int]] = None
        else:
            fw_info = repo.get_firmware_for_hardware(hw)
            if not fw_info:
                print(
                    f"No cached firmware found for {hw.model.code} ({hw.target_kind}). "
                    "Run `betop-fw-updater sync` or pass `--sync` / `--bin`."
                )
                return 1
            bin_path = fw_info.bin_path
            target_ver_str = fw_info.version_str
            target_ver_tuple = fw_info.version_tuple

        live = query_live_status(d) if not hw.is_bootloader else None
        if (
            not args.force
            and not args.dry_run
            and live
            and live.fw_version is not None
            and target_ver_tuple is not None
            and live.fw_version >= target_ver_tuple
        ):
            print(
                f"{hw.model.display_name} ({hw.role}) is already up to date "
                f"(installed {live.fw_version_str} >= {target_ver_str}). Use --force to re-flash."
            )
            continue

        fw_bytes = bin_path.read_bytes()
        # Pre-validate binary before asking for confirmation
        if hw.protocol_id == 15:
            parse_protocol15_firmware(fw_bytes)
        elif hw.protocol_id == 16:
            parse_protocol16_firmware(fw_bytes)

        print(f"\nReady to flash {hw.model.display_name} [{hw.role}] ({d.vid:04x}:{d.pid:04x})")
        print(f"  Installed version : {live.fw_version_str if live else 'Bootloader mode'}")
        print(f"  Target firmware   : {target_ver_str} ({bin_path})")
        print(f"  Mode              : {'DRY RUN (verify only)' if args.dry_run else 'LIVE FLASH'}")

        if not args.dry_run and not args.yes:
            ans = input("Proceed with flashing? Do NOT unplug USB during update [y/N]: ").strip().lower()
            if ans not in ("y", "yes"):
                print("Cancelled.")
                return 0

        flash_matched_hardware(
            dev=d,
            hw=hw,
            firmware_bytes=fw_bytes,
            dry_run=bool(args.dry_run),
            log_cb=lambda m: print(f"  {m}"),
            progress_cb=lambda m, p: print(f"[{p:3d}%] {m}"),
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="betop-fw-updater",
        description="Native Linux GUI & CLI firmware updater for BEITONG (Betop) controllers & 2.4G dongles.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--cache-dir", help="Custom firmware cache directory (default: ~/.cache/betop-fw-updater)")
    p.add_argument("--fw-dir", help="Optional local update/fw directory to search before cache")

    sub = p.add_subparsers(dest="command")

    sub.add_parser("gui", help="Launch the native PyQt6 graphical interface (default when no command given)")
    sub.add_parser("status", help="Detect connected BEITONG controllers/dongles and show live & cached firmware versions")
    sub.add_parser("check", help="Query BEITONG servers for the latest firmware packages")
    sub.add_parser("models", help="List recognized BEITONG controller & dongle USB IDs and native flash support")
    sub.add_parser("lock-xinput", help="Run the XUSB10 XInput handshake on connected BEITONG devices")

    p_sync = sub.add_parser("sync", help="Download and extract the latest firmware files from BEITONG's server")
    p_sync.add_argument("--force", action="store_true", help="Re-download even if cached version matches server")
    p_sync.add_argument("--include-resources", action="store_true", help="Also download the optional pc_joyu_resources pack")

    p_upd = sub.add_parser("update", help="Flash matched firmware to connected BEITONG controller and/or dongle")
    p_upd.add_argument("--target", choices=("auto", "gamepad", "dongle", "all"), default="auto")
    p_upd.add_argument("--sync", action="store_true", help="Sync latest firmware from BEITONG server before updating")
    p_upd.add_argument("--bin", help="Flash a specific local .bin firmware file instead of cached server firmware")
    p_upd.add_argument("--dry-run", action="store_true", help="Verify binary headers, SHA-256, and packets without writing")
    p_upd.add_argument("--force", action="store_true", help="Flash even if installed version is already >= target")
    p_upd.add_argument("-y", "--yes", action="store_true", help="Skip interactive confirmation prompt")

    p_udev = sub.add_parser("install-udev", help="Install Linux udev rules & XUSB10 XInput lock helper")
    p_udev.add_argument("--pkexec", action="store_true", help="Use graphical pkexec instead of sudo")

    return p


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None or args.command == "gui":
        from .gui import launch_gui

        return launch_gui(
            cache_dir=pathlib.Path(args.cache_dir).expanduser() if args.cache_dir else None,
            fw_dir=pathlib.Path(args.fw_dir).expanduser() if args.fw_dir else None,
        )

    dispatch = {
        "status": _cmd_status,
        "check": _cmd_check,
        "sync": _cmd_sync,
        "update": _cmd_update,
        "models": _cmd_models,
        "lock-xinput": _cmd_lock_xinput,
        "install-udev": _cmd_install_udev,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
