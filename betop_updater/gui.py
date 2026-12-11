"""Native Linux PyQt6 GUI for BEITONG (Betop) controller & 2.4G dongle firmware updates."""
from __future__ import annotations

import pathlib
import sys
import traceback
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .catalog import MatchedHardware
from .cloud import FirmwareRepository, LocalFirmwareInfo, RemotePackageInfo
from .hid_transport import HidDeviceInfo, detect_switch_fallback, scan_betop_hidraw_devices
from .protocol_kp import LiveDeviceStatus, flash_matched_hardware, query_live_status
from .udev_setup import install_udev_rules, is_udev_installed
from .xinput_lock import lock_all_connected_xinput


@dataclass
class ScannedDevice:
    hid: HidDeviceInfo
    hw: MatchedHardware
    live: LiveDeviceStatus
    cached_fw: Optional[LocalFirmwareInfo]


class SyncWorker(QThread):
    progress = pyqtSignal(str, int)
    log = pyqtSignal(str)
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, repo: FirmwareRepository, force: bool = False):
        super().__init__()
        self.repo = repo
        self.force = force

    def run(self) -> None:
        try:
            def _cb(msg: str, pct: int) -> None:
                self.progress.emit(msg, pct)
                if pct in (5, 95, 100):
                    self.log.emit(msg)

            remote = self.repo.sync_from_server(force=self.force, progress_cb=_cb)
            self.finished_ok.emit(remote)
        except Exception as exc:
            self.failed.emit(f"{exc}\n{traceback.format_exc(limit=3)}")


class FlashWorker(QThread):
    progress = pyqtSignal(str, int)
    log = pyqtSignal(str)
    finished_ok = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(
        self,
        dev: HidDeviceInfo,
        hw: MatchedHardware,
        fw_bytes: bytes,
        dry_run: bool = False,
    ):
        super().__init__()
        self.dev = dev
        self.hw = hw
        self.fw_bytes = fw_bytes
        self.dry_run = dry_run

    def run(self) -> None:
        try:
            flash_matched_hardware(
                dev=self.dev,
                hw=self.hw,
                firmware_bytes=self.fw_bytes,
                dry_run=self.dry_run,
                log_cb=self.log.emit,
                progress_cb=self.progress.emit,
            )
            verb = "Dry-run verification" if self.dry_run else "Firmware update"
            self.finished_ok.emit(f"{verb} completed for {self.hw.model.display_name} ({self.hw.role}).")
        except Exception as exc:
            self.failed.emit(f"{exc}\n{traceback.format_exc(limit=4)}")


class DeviceCard(QFrame):
    update_requested = pyqtSignal(object, bool, object)  # (ScannedDevice, dry_run, optional_bin_path)

    def __init__(self, item: ScannedDevice, busy: bool = False):
        super().__init__()
        self.item = item
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setObjectName("DeviceCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        # Header row: model title + status badge
        top = QHBoxLayout()
        role_label = {
            "gamepad": "Wired Gamepad",
            "dongle": "2.4G Wireless Dongle",
            "gamepad_bootloader": "Gamepad Bootloader (Recovery)",
            "dongle_bootloader": "Dongle Bootloader (Recovery)",
        }.get(item.hw.role, item.hw.role)

        title = QLabel(f"{item.hw.model.display_name}  •  {role_label}")
        title_font = QFont()
        title_font.setPointSize(11)
        title_font.setBold(True)
        title.setFont(title_font)
        top.addWidget(title, 1)

        badge_text, badge_color = self._compute_badge(item)
        badge = QLabel(badge_text)
        badge.setStyleSheet(
            f"background-color: {badge_color}; color: white; padding: 3px 9px; "
            f"border-radius: 10px; font-weight: bold; font-size: 11px;"
        )
        top.addWidget(badge)
        layout.addLayout(top)

        # Details row
        installed_str = "Bootloader Recovery Mode" if item.hw.is_bootloader else item.live.fw_version_str
        bat_str = f"  |  Battery: {item.live.battery_pct}%" if item.live.battery_pct is not None else ""
        cached_str = item.cached_fw.version_str if item.cached_fw else "Not synced yet"
        perm_str = "OK" if item.hid.accessible else "PERMISSION DENIED (install udev rules)"

        details = QLabel(
            f"USB: {item.hid.vid:04x}:{item.hid.pid:04x} ({item.hid.hidraw_path}, access: {perm_str}){bat_str}\n"
            f"Installed Firmware: {installed_str}    |    Latest Available: {cached_str}"
        )
        details.setStyleSheet("color: #cdd6f4; font-size: 12px;")
        layout.addWidget(details)

        if item.cached_fw and item.cached_fw.changelog:
            first_lines = "\n".join(item.cached_fw.changelog.splitlines()[:3])
            notes = QLabel(f"Release notes: {first_lines}")
            notes.setWordWrap(True)
            notes.setStyleSheet("color: #a6adc8; font-size: 11px;")
            layout.addWidget(notes)

        # Action buttons row
        btns = QHBoxLayout()
        btns.setSpacing(8)

        btn_update = QPushButton("Update Firmware" if not item.hw.is_bootloader else "Recover / Flash Firmware")
        btn_update.setEnabled(
            not busy and item.hid.accessible and item.hw.can_flash_natively and item.cached_fw is not None
        )
        btn_update.setStyleSheet(
            "QPushButton { background-color: #3b82f6; color: white; font-weight: bold; "
            "padding: 6px 14px; border-radius: 6px; } "
            "QPushButton:disabled { background-color: #45475a; color: #9399b2; }"
        )
        btn_update.clicked.connect(lambda: self.update_requested.emit(self.item, False, None))
        btns.addWidget(btn_update)

        btn_dry = QPushButton("Verify Only (Dry Run)")
        btn_dry.setEnabled(not busy and item.hw.can_flash_natively and item.cached_fw is not None)
        btn_dry.clicked.connect(lambda: self.update_requested.emit(self.item, True, None))
        btns.addWidget(btn_dry)

        btn_local = QPushButton("Flash Local .bin...")
        btn_local.setEnabled(not busy and item.hid.accessible and item.hw.can_flash_natively)
        btn_local.clicked.connect(self._pick_local_bin)
        btns.addWidget(btn_local)

        btns.addStretch(1)
        layout.addLayout(btns)

    def _pick_local_bin(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Select Firmware .bin for {self.item.hw.model.code} ({self.item.hw.target_kind})",
            str(pathlib.Path.home()),
            "Firmware Binaries (*.bin);;All Files (*)",
        )
        if path:
            self.update_requested.emit(self.item, False, pathlib.Path(path))

    @staticmethod
    def _compute_badge(item: ScannedDevice) -> tuple[str, str]:
        if not item.hid.accessible:
            return "Needs USB Rules", "#dc2626"
        if item.hw.is_bootloader:
            return "Bootloader Recovery", "#d97706"
        if not item.hw.can_flash_natively:
            return f"Read-Only (Proto {item.hw.protocol_id})", "#6b7280"
        if item.cached_fw is None:
            return "Click Sync to Check", "#475569"
        if item.live.fw_version is not None:
            if item.cached_fw.version_tuple > item.live.fw_version:
                return f"Update -> {item.cached_fw.version_str}", "#16a34a"
            return "Up to Date", "#2563eb"
        return f"Available: {item.cached_fw.version_str}", "#0284c7"


class MainWindow(QMainWindow):
    def __init__(self, repo: FirmwareRepository):
        super().__init__()
        self.repo = repo
        self.sync_worker: Optional[SyncWorker] = None
        self.flash_worker: Optional[FlashWorker] = None
        self._last_device_signature: Optional[tuple] = None

        self.setWindowTitle(f"BEITONG Linux Firmware Updater v{__version__}")
        self.resize(780, 620)
        self._apply_theme()
        self._build_ui()

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(2500)
        self.poll_timer.timeout.connect(self._auto_poll_devices)
        self.poll_timer.start()

        self.refresh_devices(force_redraw=True)
        # Auto-check server metadata on startup if no firmware is cached yet
        if not self.repo.fw_dir.exists() or not any(self.repo.fw_dir.glob("*.bin")):
            self._append_log("No local BEITONG firmware cache yet. Click 'Check & Download Latest Firmware' to sync from BEITONG servers.")

    def _apply_theme(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background-color: #1e1e2e;
                color: #cdd6f4;
                font-family: "Inter", "Noto Sans", "Sans Serif";
            }
            #DeviceCard {
                background-color: #26263a;
                border: 1px solid #3c3c58;
                border-radius: 10px;
            }
            QPushButton {
                background-color: #313244;
                color: #cdd6f4;
                border: 1px solid #45475a;
                border-radius: 6px;
                padding: 6px 12px;
            }
            QPushButton:hover {
                background-color: #45475a;
            }
            QPushButton:disabled {
                color: #6c7086;
            }
            QProgressBar {
                border: 1px solid #45475a;
                border-radius: 6px;
                background-color: #181825;
                text-align: center;
                height: 20px;
            }
            QProgressBar::chunk {
                background-color: #3b82f6;
                border-radius: 5px;
            }
            QTextEdit {
                background-color: #11111b;
                color: #a6e3a1;
                border: 1px solid #313244;
                border-radius: 6px;
                font-family: monospace;
                font-size: 11px;
            }
            """
        )

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(16, 14, 16, 14)
        main.setSpacing(10)

        # Top header bar
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        h1 = QLabel("BEITONG Native Linux Firmware Updater")
        f = QFont()
        f.setPointSize(14)
        f.setBold(True)
        h1.setFont(f)
        sub = QLabel("Auto-detects connected BEITONG controllers & 2.4G dongles and syncs official firmware from BEITONG servers.")
        sub.setStyleSheet("color: #a6adc8; font-size: 12px;")
        title_box.addWidget(h1)
        title_box.addWidget(sub)
        hdr.addLayout(title_box, 1)
        main.addLayout(hdr)

        # Toolbar buttons
        bar = QHBoxLayout()
        bar.setSpacing(8)

        self.btn_sync = QPushButton("Check && Download Latest Firmware")
        self.btn_sync.setStyleSheet(
            "QPushButton { background-color: #16a34a; color: white; font-weight: bold; padding: 7px 14px; }"
            "QPushButton:hover { background-color: #15803d; }"
        )
        self.btn_sync.clicked.connect(lambda: self.start_sync(force=False))
        bar.addWidget(self.btn_sync)

        self.btn_refresh = QPushButton("Refresh Devices")
        self.btn_refresh.clicked.connect(lambda: self.refresh_devices(force_redraw=True, run_lock=True))
        bar.addWidget(self.btn_refresh)

        self.btn_udev = QPushButton("Install USB / XInput Rules")
        self.btn_udev.clicked.connect(self.install_udev_clicked)
        bar.addWidget(self.btn_udev)

        bar.addStretch(1)
        main.addLayout(bar)

        # Warning banner (hidden unless needed)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet(
            "background-color: #7c2d12; color: #fed7aa; border: 1px solid #ea580c; "
            "border-radius: 6px; padding: 8px 10px; font-size: 12px;"
        )
        self.banner.hide()
        main.addWidget(self.banner)

        # Scroll area for connected device cards
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(10)
        self.scroll.setWidget(self.cards_container)
        main.addWidget(self.scroll, 3)

        # Progress bar + status
        self.status_label = QLabel("Ready.")
        self.status_label.setStyleSheet("color: #bac2de; font-size: 12px;")
        main.addWidget(self.status_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        main.addWidget(self.progress)

        # Activity log
        log_lbl = QLabel("Activity Log")
        log_lbl.setStyleSheet("color: #a6adc8; font-size: 11px; font-weight: bold;")
        main.addWidget(log_lbl)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMinimumHeight(120)
        self.log_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        main.addWidget(self.log_box, 2)

    @property
    def is_busy(self) -> bool:
        return (self.sync_worker is not None and self.sync_worker.isRunning()) or (
            self.flash_worker is not None and self.flash_worker.isRunning()
        )

    def _set_controls_busy(self, busy: bool) -> None:
        self.btn_sync.setEnabled(not busy)
        self.btn_refresh.setEnabled(not busy)
        self.btn_udev.setEnabled(not busy)

    def _append_log(self, text: str) -> None:
        self.log_box.append(text)
        sb = self.log_box.verticalScrollBar()
        if sb:
            sb.setValue(sb.maximum())

    def _auto_poll_devices(self) -> None:
        if not self.is_busy:
            self.refresh_devices(force_redraw=False)

    def refresh_devices(self, force_redraw: bool = False, run_lock: bool = False) -> None:
        if run_lock:
            locked = lock_all_connected_xinput()
            for r in locked:
                self._append_log(f"XInput lock sent to {r.vid:04x}:{r.pid:04x}: {r.detail}")

        switch_hits = detect_switch_fallback()
        udev_ok = is_udev_installed()

        raw_devs = scan_betop_hidraw_devices()
        chosen: dict[tuple[int, int, str], HidDeviceInfo] = {}
        for d in raw_devs:
            key = (d.vid, d.pid, d.phys)
            if key not in chosen or (d.has_betop_vendor_usage and not chosen[key].has_betop_vendor_usage):
                chosen[key] = d

        signature = (
            tuple((d.vid, d.pid, d.hidraw_path, d.accessible) for d in chosen.values()),
            tuple(switch_hits),
            udev_ok,
            self.is_busy,
        )
        if not force_redraw and signature == self._last_device_signature:
            return
        self._last_device_signature = signature

        # Update warning banner
        warnings: list[str] = []
        if switch_hits:
            names = ", ".join(f"{name} ({path})" for path, name in switch_hits)
            warnings.append(
                f"Detected BEITONG controller in Nintendo Switch fallback mode ({names}). "
                "Click 'Install USB / XInput Rules' and replug the USB cable to lock XInput mode."
            )
        if not udev_ok:
            warnings.append(
                "System udev rules are not installed yet (needed for non-root HID flashing & automatic XInput mode lock). "
                "Click 'Install USB / XInput Rules' above."
            )
        if warnings:
            self.banner.setText("\n".join(warnings))
            self.banner.show()
        else:
            self.banner.hide()

        self.btn_udev.setText("Reinstall USB / XInput Rules" if udev_ok else "Install USB / XInput Rules")

        # Rebuild cards
        while self.cards_layout.count():
            child = self.cards_layout.takeAt(0)
            w = child.widget() if child else None
            if w is not None:
                w.deleteLater()

        matched_items: list[ScannedDevice] = []
        for d in chosen.values():
            if not d.matched:
                continue
            live = query_live_status(d) if (d.accessible and not d.matched.is_bootloader) else LiveDeviceStatus()
            cached_fw = self.repo.get_firmware_for_hardware(d.matched)
            matched_items.append(ScannedDevice(hid=d, hw=d.matched, live=live, cached_fw=cached_fw))

        if not matched_items:
            empty = QLabel(
                "No BEITONG controller or 2.4G dongle detected.\n\n"
                "Plug in your BEITONG controller via USB cable (or insert the 2.4G wireless dongle) — "
                "this window refreshes automatically."
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #9399b2; font-size: 13px; padding: 36px;")
            self.cards_layout.addWidget(empty)
        else:
            for item in matched_items:
                card = DeviceCard(item, busy=self.is_busy)
                card.update_requested.connect(self.start_flash)
                self.cards_layout.addWidget(card)

        self.cards_layout.addStretch(1)

    def install_udev_clicked(self) -> None:
        ok, msg = install_udev_rules(use_pkexec=True)
        self._append_log(msg)
        if ok:
            QMessageBox.information(
                self,
                "USB Rules Installed",
                f"{msg}\n\nIf your controller is currently plugged in, unplug and replug it once.",
            )
        else:
            QMessageBox.warning(self, "Could Not Install USB Rules", msg)
        self.refresh_devices(force_redraw=True)

    def start_sync(self, force: bool = False) -> None:
        if self.is_busy:
            return
        self._set_controls_busy(True)
        self.progress.setValue(0)
        self.status_label.setText("Contacting BEITONG servers...")
        self._append_log("Checking BEITONG update servers (api.betopfun.com)...")

        self.sync_worker = SyncWorker(self.repo, force=force)
        self.sync_worker.progress.connect(self._on_progress)
        self.sync_worker.log.connect(self._append_log)
        self.sync_worker.finished_ok.connect(self._on_sync_ok)
        self.sync_worker.failed.connect(self._on_worker_failed)
        self.sync_worker.start()

    def _on_sync_ok(self, remote: dict[str, RemotePackageInfo]) -> None:
        self._set_controls_busy(False)
        for appid, pkg in remote.items():
            self._append_log(f"Server [{appid}]: ver={pkg.update_app_ver} ({pkg.download_url})")
        self.status_label.setText("Firmware cache synced with BEITONG servers.")
        self.progress.setValue(100)
        self.refresh_devices(force_redraw=True)

    def start_flash(
        self,
        item: ScannedDevice,
        dry_run: bool,
        custom_bin: Optional[pathlib.Path],
    ) -> None:
        if self.is_busy:
            return

        bin_path = custom_bin or (item.cached_fw.bin_path if item.cached_fw else None)
        if not bin_path or not bin_path.exists():
            QMessageBox.warning(self, "Missing Firmware", "No firmware binary available. Sync from BEITONG server first.")
            return

        target_ver = custom_bin.name if custom_bin else (item.cached_fw.version_str if item.cached_fw else "unknown")
        if not dry_run:
            installed = "Bootloader Recovery" if item.hw.is_bootloader else item.live.fw_version_str
            reply = QMessageBox.question(
                self,
                "Confirm Firmware Update",
                f"Flash firmware to {item.hw.model.display_name} ({item.hw.role})?\n\n"
                f"Installed version: {installed}\n"
                f"Target firmware: {target_ver}\n"
                f"File: {bin_path.name}\n\n"
                "Do NOT unplug the USB cable or dongle until the update completes.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        fw_bytes = bin_path.read_bytes()
        self._set_controls_busy(True)
        self.progress.setValue(0)
        self.status_label.setText(f"{'Verifying' if dry_run else 'Flashing'} {item.hw.model.code}...")
        self._append_log(
            f"=== Starting {'DRY RUN' if dry_run else 'FIRMWARE UPDATE'} for {item.hw.model.code} ({item.hw.role}) ==="
        )
        self.refresh_devices(force_redraw=True)

        self.flash_worker = FlashWorker(item.hid, item.hw, fw_bytes, dry_run=dry_run)
        self.flash_worker.progress.connect(self._on_progress)
        self.flash_worker.log.connect(self._append_log)
        self.flash_worker.finished_ok.connect(self._on_flash_ok)
        self.flash_worker.failed.connect(self._on_worker_failed)
        self.flash_worker.start()

    def _on_progress(self, msg: str, pct: int) -> None:
        self.status_label.setText(msg)
        self.progress.setValue(max(0, min(100, pct)))

    def _on_flash_ok(self, msg: str) -> None:
        self._set_controls_busy(False)
        self.status_label.setText(msg)
        self.progress.setValue(100)
        self._append_log(f"SUCCESS: {msg}")
        self.refresh_devices(force_redraw=True)
        QMessageBox.information(self, "Complete", msg)

    def _on_worker_failed(self, err: str) -> None:
        self._set_controls_busy(False)
        self.status_label.setText("Operation failed. See Activity Log for details.")
        self._append_log(f"ERROR: {err}")
        self.refresh_devices(force_redraw=True)
        QMessageBox.critical(self, "Error", err.splitlines()[0])


def launch_gui(
    cache_dir: Optional[pathlib.Path] = None,
    fw_dir: Optional[pathlib.Path] = None,
) -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("BEITONG Linux Firmware Updater")
    repo = (
        FirmwareRepository(cache_dir=cache_dir, extra_fw_dir=fw_dir)
        if cache_dir is not None
        else FirmwareRepository(extra_fw_dir=fw_dir)
    )
    win = MainWindow(repo)
    win.show()
    return app.exec()
