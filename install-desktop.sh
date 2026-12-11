#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"

chmod +x "${REPO_DIR}/betop-fw-updater"
mkdir -p "${BIN_DIR}" "${APP_DIR}"

ln -sf "${REPO_DIR}/betop-fw-updater" "${BIN_DIR}/betop-fw-updater"

cat > "${APP_DIR}/betop-fw-updater.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=BEITONG Linux Firmware Updater
Comment=Native Linux firmware updater for BEITONG controllers and 2.4G dongles
Exec=${BIN_DIR}/betop-fw-updater gui
Icon=input-gaming
Terminal=false
Categories=Utility;HardwareSettings;Game;
Keywords=BEITONG;Betop;KP50B;controller;gamepad;firmware;updater;
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DIR}" || true
fi

echo "Installed CLI/GUI launcher: ${BIN_DIR}/betop-fw-updater"
echo "Installed Desktop Entry   : ${APP_DIR}/betop-fw-updater.desktop"
