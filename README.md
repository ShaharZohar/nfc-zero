<p align="center">
  <img src="assets/nfc_zero_100.png" alt="NFC-ZERO Icon" width="96" height="96">
</p>

<h1 align="center">NFC-ZERO</h1>

<p align="center">
  <strong>13.56 MHz NFC Reader, Writer &amp; Cloner for M5Stack Cardputer Zero + RFID-RC522</strong><br>
  320×170 Rich TUI • Pure-Python MFRC522 SPI Driver • Companion Web UI • APPLaunch Integration • Flipper Zero <code>.nfc</code> Support
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Hardware-M5Stack%20Cardputer%20Zero-0ea5e9.svg" alt="M5Stack Cardputer Zero">
  <img src="https://img.shields.io/badge/NFC-RFID--RC522%2013.56MHz-10b981.svg" alt="RFID-RC522 13.56MHz">
</p>

---

## Screenshots

| Cardputer Zero TUI — Main Menu | Cardputer Zero TUI — Clone Tag |
| :---: | :---: |
| ![NFC-ZERO Main Menu TUI](docs/screenshots/1-tui-main.png) | ![NFC-ZERO Clone Tag TUI](docs/screenshots/2-tui-clone.png) |

<p align="center">
  <strong>Companion Flask Web UI (Phone / Laptop Browser — Port 8080)</strong><br><br>
  <img src="docs/screenshots/3-web-ui.png" alt="NFC-ZERO Companion Web UI" width="92%">
</p>

---

<img width="1600" height="1439" alt="WhatsApp Image 2026-12-18 at 09 45 58" src="https://github.com/user-attachments/assets/34112c52-92f2-49ab-8aca-5d12dee7fb28" />


## Why NFC-ZERO?

The Cardputer Zero's built-in NFC menu and `BruceCardputerZero` probe for the official M5Stack **ST25R3916** NFC Cap, which causes *"NFC Cap unavailable"* or *"cannot claim NFC CS GPIO22"* when using a generic blue **RFID-RC522 (MFRC522)** module.

**NFC-ZERO** solves this with a self-contained, pure-Python **MFRC522 SPI driver** built specifically for the Cardputer Zero:
- Targets **`/dev/spidev0.1` (`bus=0, device=1`, `G7 / CS1`)** — **never** `device=0` (`CE0`), which drives the Cardputer Zero's built-in 320×170 LCD.
- Runs at **`1 MHz`** by default to eliminate shared SPI0 bus crosstalk and display flickering.
- Controls `RST` on **`GPIO22`** with graceful fallback (`RPi.GPIO` / `rpi-lgpio` → `lgpio` → `pinctrl` → MFRC522 soft reset `0x0F`).
- Supports genuine NXP `MFRC522` (`0x91`, `0x92`) as well as common RC522 clones (`FM17522` `0x88`, `0x18`, etc.) with automatic RF-field cycling so halted cards always wake cleanly.

---

## Features

- **320×170 Interactive Rich TUI Dashboard:**
  - Live header bar showing companion Web UI address (`WEB: <ip>:8080` / `OFF`) and live chip status (`RC522 0x92`, `DEMO`, or `NO RC522`).
  - **`1. Read Tag`** — Continuous 13.56 MHz polling for 4-byte & 7-byte UIDs (**MIFARE Classic 1K/4K**, **NTAG213/215/216**, **MIFARE Ultralight**, ISO14443-A), full sector/page dump with built-in default key dictionary, NDEF Text/URI decoding, scrollable hex viewer, and one-key save to Vault.
  - **`2. Write Tag`** — Write Well-Known **NDEF Text** or **NDEF URL/URI** records to NTAG/Ultralight tags, or write **raw hex** to individual MIFARE Classic blocks / NTAG pages (with built-in sector-trailer & lock-byte protection + post-write verification).
  - **`3. Clone Tag`** — Guided 4-option cloner:
    1. **Choose from Saved (`N`)** — Pick any tag from your Vault as the clone source.
    2. **Scan Source Tag** — Live-scan a source tag directly from the coil.
    3. **Mode Toggle** — **Data Only (Safe)** or **Full + UID (Magic Gen1A / Gen2 CUID)** with automatic BCC calculation.
    4. **Start Clone & Verify** — Live polling wait screen + per-block/page progress and verification.
  - **`4. Saved Tags`** — Persistent JSON vault (`tags/`) with hex inspection, quick-clone, delete, and **Flipper Zero `.nfc`** export/import.
  - **`5. Hardware Check`** — Live `/dev/spidev0.1` & `VersionReg (0x37)` probe, `GPIO22` reset check, and on-screen wiring checklist.
  - **`6. Settings`** — Configure hardware mode (`auto` / `rc522` / `mock`), SPI speed (`500 kHz` / `1 MHz` / `2 MHz`), RST pin (`GPIO22`), antenna gain (`0..7`), write verification, and Web UI toggle, persisted to `config.yaml`.
- **Companion Flask Web UI (Port `8080`):** Offline-ready dark cyberdeck interface to scan, inspect hex dumps, write NDEF/raw hex, clone tags, and import/export `.nfc` files from any phone or laptop on your Wi-Fi / Tailscale network.
- **Native APPLaunch Icon:** Includes a crisp 100×100 launcher icon (`assets/nfc_zero_100.png`) and one-command installer (`./install-launcher.sh`) so you can launch **NFC-ZERO** directly from the Cardputer Zero home screen.
- **Built-in Demo Simulator (`--demo`):** Test reading, NDEF writing, vault saving, and Magic CUID UID cloning on macOS or Linux without hardware attached.

---

## Hardware & Direct Wiring Guide

### Required Parts
1. **M5Stack Cardputer Zero** (Raspberry Pi CM0, 14-pin top expansion header)
2. **RFID-RC522 (MFRC522)** 13.56 MHz SPI NFC/RFID module
3. **3.3V Step-Down Voltage Regulator** (e.g., **AMS1117-3.3V** 3-pin breakout module)
4. **Female-to-Male / Female-to-Female DuPont Jumper Wires** (10 cm recommended to reduce SPI crosstalk)
5. *(Optional)* **10 µF – 100 µF electrolytic capacitor** across the 3.3V and GND pins near the RC522 to prevent voltage dips during tag scans

> [!CAUTION]
> **STRICTLY 3.3V POWER WARNING:** The Cardputer Zero's top 14-pin header only exposes **`5V OUT`** (there is **no** `3.3V` pin on that header), while the **RFID-RC522** is strictly a **3.3V** device.
> - **NEVER** connect `5V OUT` directly to the RC522's `3.3V` pin — it will permanently burn out the chip.
> - Always step `5V OUT` down to **3.3V** using an **AMS1117-3.3V** regulator (or external 3.3V supply with common `GND`).
> - Logic pins (`G7`, `G9`, `G10`, `G11`, `G22`) are native **3.3V Raspberry Pi GPIO** and connect directly to the RC522 without level shifters.

### Visual Wiring Diagram

![Cardputer Zero to RFID-RC522 Direct Wiring Diagram](docs/screenshots/4-wiring-diagram.png)

### Cardputer Zero 14-Pin Top Header Map
Looking straight into the 14-pin header on the top edge (screen facing you, microSD slot on the right):

```text
 (Left)                                                   (Right)
 +------+------+------+------+------+------+------+
 | G26  | G25  | [G22]| [G11]| [G10]| [G9] | [G7] |  TOP ROW
 | (D+) | (D-) |  RST |  SCK | MOSI | MISO |  SDA |  (All 5 data wires sit side-by-side!)
 +------+------+------+------+------+------+------+
 |5V IN | [G]  |[5V O]|  G2  |  G3  | G14  | G15  |  BOTTOM ROW
 |      | GND  |->Reg | (SDA)| (SCL)| (TX) | (RX) |
 +------+------+------+------+------+------+------+  [microSD]
```

### Pin-to-Pin Wiring Table (Direct Connection)

| RFID-RC522 Pin | Connects To | Cardputer Zero Header Location | Linux / BCM |
| :--- | :--- | :--- | :--- |
| **`SDA` (CS)** | **`G7` (`CS1`)** | Top Row, Pin 7 *(far right)* | `/dev/spidev0.1` (`bus=0, device=1`) |
| **`SCK`** | **`G11` (`CLK`)** | Top Row, Pin 4 | SPI0 SCLK (`1 MHz`) |
| **`MOSI`** | **`G10` (`MO`)** | Top Row, Pin 5 | SPI0 MOSI |
| **`MISO`** | **`G9` (`MI`)** | Top Row, Pin 6 | SPI0 MISO |
| **`RST`** | **`G22`** | Top Row, Pin 3 | `GPIO 22` (BCM) |
| **`IRQ`** | *(Leave disconnected)* | — | Not required |
| **`GND`** | **`G` (`GND`)** | Bottom Row, Pin 2 *(also tie to regulator `GND`)* | Common Ground |
| **`3.3V`** | **AMS1117-3.3V `VOUT`** | Fed by **`5V OUT`** (Bottom Row, Pin 3) → `VIN` | Strictly **3.3V** |

### Pre-Flight Power & SPI Checklist
1. Power on your Cardputer Zero and enable **EXT 5V Rail** in the Cardputer Zero hardware/power settings.
2. Confirm the tiny red **`D1`** power LED on the blue RC522 board glows steadily (and the black IC stays cool to the touch).
3. Verify `/dev/spidev0.1` exists in Linux:
   ```bash
   ls -l /dev/spidev*
   # Expected: /dev/spidev0.1
   ```
4. Make sure no leftover `/boot/firmware/config.txt` lines lock `GPIO22` (e.g., comment out any manual `gpio=22=...` or `dtoverlay=spi0-2cs` overrides if you added them previously).

---

## Installation

### 1. Clone & Install on Cardputer Zero (Raspberry Pi OS)
```bash
git clone https://github.com/ShaharZohar/nfc-zero.git
cd nfc-zero
chmod +x install.sh install-launcher.sh
./install.sh
```

What `install.sh` does:
1. Installs `python3-venv`, `python3-pip`, `python3-spidev`, and `python3-rpi-lgpio` via `apt-get`.
2. Creates `.venv` with `--system-site-packages` so `spidev` and `RPi.GPIO` are accessible inside the virtualenv.
3. Installs lightweight Python dependencies (`PyYAML`, `rich`, `Flask`) with `--no-cache-dir`.
4. Creates the `tags/` vault directory.

### 2. Add the App Icon to the Cardputer Zero Main Launcher (`APPLaunch`)
```bash
./install-launcher.sh
```
This installs:
- `/usr/local/bin/nfc-zero` (launcher wrapper starting the TUI + Web UI)
- `/usr/share/APPLaunch/share/images/nfc_zero_100.png` (100×100 RGBA icon)
- `/usr/share/APPLaunch/applications/nfc-zero.desktop` (`Terminal=true`)

Return to or refresh the Cardputer Zero launcher screen to launch **NFC-ZERO** directly from its icon.

### 3. Verify RC522 Hardware Connection
```bash
.venv/bin/python -m nfc_zero.main --rc522 --diag
```
Expected output:
```text
Backend:   rc522
Status:    OK
Chip:      MFRC522 v2.0 (0x92)   # or 0x91 / 0x88 / 0x18 depending on module batch
SPI:       /dev/spidev0.1 @ 1000000 Hz
RST Pin:   GPIO22 (RPi.GPIO)
```

---

## Usage

### Interactive 320×170 TUI + Companion Web UI
```bash
.venv/bin/python -m nfc_zero.main --web
```
Then open `http://<cardputer-ip>:8080` on your phone or laptop browser (the exact IP and port are shown at the top of the Cardputer Zero TUI).

### Offline Demo Mode (macOS / Linux without RC522 Hardware)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 -m nfc_zero.main --demo --web
```
Demo mode provides 3 switchable virtual tags (`NTAG215 Smart Poster`, `MIFARE Classic 1K Office Keyfob`, and `Blank Magic CUID Gen2`) so you can test reading, NDEF writing, vault saving, and UID cloning anywhere.

### Optional Headless `systemd` Service (Web UI Only)
```bash
# Edit User/WorkingDirectory in nfc-zero.service if your username is not 'zull'
sudo cp nfc-zero.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now nfc-zero
```

### Running Unit Tests
```bash
.venv/bin/python -m unittest discover -s tests -v
```

---

## Troubleshooting

| Symptom | Cause & Fix |
| :--- | :--- |
| **Screen flickers when scanning** | Ensure `spi_device: 1` (`G7 / CS1`) and `spi_speed_hz: 1000000` (1 MHz) in `config.yaml`. Never use `spi_device: 0` (the LCD). Use shorter 10 cm jumper wires and add a 10–100 µF capacitor across 3.3V/GND. |
| **Red `D1` LED on RC522 is off** | Enable **EXT 5V Rail** in Cardputer Zero settings and verify your AMS1117-3.3V regulator `VIN` → `5V OUT`, `GND` → `G`, `VOUT` → RC522 `3.3V`. |
| **`VersionReg=0x00` or `0xFF`** | Check that `MOSI (G10)` and `MISO (G9)` are not swapped, `SDA` is on `G7` (Top Row far-right), and `RST` is on `G22`. |
| **`Mismatch: MIFARE Classic 1K != NTAG...`** | Source and target tags must belong to the same NFC chip family: clone **MIFARE Classic 1K → MIFARE Classic 1K** (or **Magic Gen1A/Gen2 CUID** for UID cloning), and **NTAG → NTAG**. |
| **Block 0 UID write rejected** | Standard factory MIFARE Classic cards have a read-only Block 0 (UID). Use **Data Only (Safe)** mode for standard cards, or a writable **Magic Gen1A / Gen2 CUID** card for **Full + UID** cloning. |

---

## Project Structure

```text
nfc-zero/
├── assets/
│   └── nfc_zero_100.png          # 100x100 RGBA APPLaunch icon
├── docs/screenshots/             # TUI, Web UI, and wiring diagram images
├── launcher/
│   ├── nfc-zero                  # APPLaunch wrapper script
│   └── nfc-zero.desktop          # APPLaunch desktop entry
├── nfc_zero/
│   ├── config.py                 # YAML config loader & Cardputer Zero defaults
│   ├── main.py                   # CLI entrypoint (--demo, --rc522, --web, --diag)
│   ├── hardware/
│   │   ├── mfrc522.py            # Pure-Python MFRC522 SPI driver (spidev0.1)
│   │   └── mock_reader.py        # Virtual 3-tag demo simulator
│   ├── nfc/
│   │   ├── models.py             # TagInfo, TagDump, OperationResult
│   │   ├── ndef.py               # Pure-Python NDEF Text/URI & Type 2 TLV codec
│   │   └── service.py            # Thread-safe Reader, Writer & Cloner service
│   ├── storage/
│   │   └── tag_store.py          # JSON Tag Vault + Flipper Zero .nfc interop
│   └── ui/
│       ├── dashboard.py          # 320x170 Rich TUI dashboard
│       └── web.py                # Companion Flask Web UI (port 8080)
├── tests/                        # Unit test suite (12 tests)
├── config.yaml                   # Default hardware & UI configuration
├── install.sh                    # Cardputer Zero dependency installer
├── install-launcher.sh           # APPLaunch icon & .desktop installer
├── nfc-zero.service              # Optional headless systemd service
└── requirements.txt              # Python dependencies
```

---

## Disclaimer

NFC-ZERO is provided **for educational, research, and personal backup/interoperability purposes only** on NFC/RFID tags and systems you own or have explicit authorization to test.

## License

Licensed under the [MIT License](LICENSE) — Copyright (c) 2026 Shahar Zohar.
