#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Installing NFC-ZERO launcher icon and desktop entry into APPLaunch..."
sudo install -m 755 "${APP_DIR}/launcher/nfc-zero" /usr/local/bin/nfc-zero
sudo install -m 644 "${APP_DIR}/assets/nfc_zero_100.png" /usr/share/APPLaunch/share/images/nfc_zero_100.png
sudo install -m 644 "${APP_DIR}/launcher/nfc-zero.desktop" /usr/share/APPLaunch/applications/nfc-zero.desktop

echo "Done! NFC-ZERO is now registered in /usr/share/APPLaunch/applications/."
echo "Return to or refresh the Cardputer Zero launcher to see the NFC-ZERO icon."
