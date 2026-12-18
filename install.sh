#!/usr/bin/env bash
set -euo pipefail

# Installer for M5Stack Cardputer Zero (Raspberry Pi OS / aarch64)
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${APP_DIR}/.venv"

echo "[1/4] Updating apt and installing SPI / GPIO system packages..."
sudo apt-get update -y
sudo apt-get install -y \
  python3-venv \
  python3-pip \
  python3-spidev \
  python3-rpi-lgpio

echo "[2/4] Creating Python virtualenv with system site-packages (for spidev/lgpio)..."
python3 -m venv --system-site-packages "${VENV_DIR}"
"${VENV_DIR}/bin/pip" install --upgrade pip

echo "[3/4] Installing lightweight Python dependencies..."
"${VENV_DIR}/bin/pip" install --no-cache-dir -r "${APP_DIR}/requirements.txt"

echo "[4/4] Creating tags vault directory..."
mkdir -p "${APP_DIR}/tags"

echo ""
echo "Installation complete!"
echo ""
echo "REMINDER (Cardputer Zero + RC522):"
echo "  1. Enable EXT 5V Rail in Cardputer Zero settings."
echo "  2. Power RC522 3.3V via a 3.3V step-down regulator (NEVER 5V direct!)."
echo "  3. Direct Top Row wiring: RST->G22, SCK->G11, MOSI->G10, MISO->G9, SDA->G7 (CS1)."
echo ""
echo "Verify RC522 hardware:"
echo "  ${VENV_DIR}/bin/python -m nfc_zero.main --rc522 --diag"
echo ""
echo "Launch 320x170 TUI (+ optional Web UI):"
echo "  ${VENV_DIR}/bin/python -m nfc_zero.main --web"
