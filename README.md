# BEITONG Linux Firmware Updater

A standalone, **100% native Linux** GUI + CLI firmware updater for **BEITONG (Betop)** controllers and 2.4G wireless dongles — no Wine, Bottles, or Electron Game Hall required.

> [!WARNING]
> **Experimental Software Disclaimer:** This is an unofficial, experimental third-party tool provided **"as is" without warranty of any kind**. Flashing controller firmware always carries inherent risk; the authors and contributors are **not responsible for any flash failure, bricked devices, hardware damage, or data loss**. Use at your own risk.
>
> **Hardware Testing Scope:** Physical hardware testing has **only** been performed on the **BEITONG Kunpeng 50B (`KP50B`, `20bc:5133`)** controller (the model owned by the author). All other listed BEITONG controllers and 2.4G dongles (`KP50C`, `KP50D1`, `KP50D2`, `KP20`, `KP40`, and dongles) are implemented from protocol definitions and have **not** been flash-tested on real hardware. Always run **Verify Only (Dry Run)** (`betop-fw-updater update --dry-run`) first.

## Features

- **Native PyQt6 GUI** (`betop-fw-updater` or launch **BEITONG Firmware Updater** from your desktop application menu)
- **Full Console CLI** (`status`, `check`, `sync`, `update`, `lock-xinput`, `install-udev`, `models`)
- **Direct BEITONG Server Integration**: Queries `api.betopfun.com/pcPublic.php` natively (DES-CBC + MD5 signing) and downloads/extracts only `update/fw/` from BEITONG's CDN (`game.cdn.betophall.com`) into `~/.cache/betop-fw-updater/fw/`
- **Automatic Model & Dongle Matching**: Recognizes BEITONG KP-series controllers, 2.4G dongles, and bootloader recovery IDs (`20bc:*` / `20dd:*`), reads live installed firmware versions (`02 55`) and battery levels (`02 15`) over `/dev/hidraw*`
- **Verified Native Flashing**:
  - **Protocol 15 (Gamepad MCU)**: Two-stage RF MCU (`0x02`) + Main MCU (`0x01` via `20dd` bootloader) with SHA-256 and CRC16-XMODEM verification, plus automatic bootloader recovery if interrupted. Supported for **KP50B, KP50C, KP50D1, KP50D2, KP20, KP40**.
  - **Protocol 16 (2.4G Dongle MCU)**: Direct flash (`0x10`) with runtime SHA-256 and CRC16-XMODEM verification for **KP50B, KP50C, KP50D1, KP50D2, KP20, KP40**.
  - **Fail-closed safety**: Other recognized BEITONG models (e.g. KP40B/D/E, KP20D/EB, KP70/70C) are detected for version checking and safely refused for flashing until their protocols are verified.
- **Built-in Linux XInput Mode Lock (`XUSB10`)**: Firmware flashing can **only** be performed while the controller is in XInput mode (`20bc:*`). On Linux, KP-series controllers time out after ~1.5s without the Windows `MSFT100`/`XUSB10` handshake and automatically fall back to Nintendo Switch Pro mode (`057e:2009`), where firmware updates are unavailable — the built-in mode lock keeps the controller in XInput mode so detection and flashing work reliably.

## Quick Setup

1. Install the desktop menu entry & `~/.local/bin/betop-fw-updater` launcher:
   ```bash
   ./install-desktop.sh
   ```
2. Open **BEITONG Firmware Updater** from your application menu (or run `betop-fw-updater`), then click **Install USB / XInput Rules** once (prompts via Polkit/pkexec).
3. Click **Check & Download Latest Firmware**, connect your controller or 2.4G dongle, and click **Update Firmware**.

## Console Commands

```bash
betop-fw-updater                     # Launch native PyQt6 GUI
betop-fw-updater status              # Show connected controller/dongle, live & cached versions
betop-fw-updater check               # Query BEITONG server for latest update packages
betop-fw-updater sync                # Download & extract latest firmware files into cache
betop-fw-updater update --dry-run    # Verify matched firmware & headers without writing
betop-fw-updater update              # Flash connected controller/dongle (prompts to confirm)
betop-fw-updater update --target dongle
betop-fw-updater lock-xinput         # Send XUSB10 handshake to connected KP-series devices
betop-fw-updater install-udev        # Install udev rules & XUSB10 helper via sudo
betop-fw-updater models              # List supported USB IDs and protocols
```

## Portable AppImage

Download the latest `BEITONG_Linux_Firmware_Updater-*-x86_64.AppImage` from **GitHub Releases**, or build it locally with `uv`:

```bash
./build-appimage.sh
./dist/BEITONG_Linux_Firmware_Updater-0.1.0-x86_64.AppImage
```
