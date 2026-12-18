"""Pure-Python MFRC522 SPI driver tailored for M5Stack Cardputer Zero.

Wiring (direct to Cardputer Zero 14-pin top header):
  SDA (CS) -> G7  (CS1)  => /dev/spidev0.1 (bus=0, device=1)
  SCK      -> G11 (CLK)
  MOSI     -> G10 (MO)
  MISO     -> G9  (MI)
  RST      -> G22 (BCM 22)
  GND      -> G   (GND)
  3.3V     -> 3.3V regulated output (NEVER 5V direct!)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import List, Optional, Tuple

from .base import BaseNfcDriver, HardwareDiagnostics

# MFRC522 Commands
PCD_IDLE = 0x00
PCD_AUTHENT = 0x0E
PCD_RECEIVE = 0x08
PCD_TRANSMIT = 0x04
PCD_TRANSCEIVE = 0x0C
PCD_RESETPHASE = 0x0F
PCD_CALCCRC = 0x03

# PICC (ISO14443-A / MIFARE / NTAG) Commands
PICC_REQIDL = 0x26
PICC_REQALL = 0x52
PICC_ANTICOLL_CL1 = 0x93
PICC_ANTICOLL_CL2 = 0x95
PICC_AUTHENT1A = 0x60
PICC_AUTHENT1B = 0x61
PICC_READ = 0x30
PICC_WRITE = 0xA0
PICC_UL_WRITE = 0xA2
PICC_HALT = 0x50

# MFRC522 Registers
REG_COMMAND = 0x01
REG_COM_I_EN = 0x02
REG_DIV_I_EN = 0x03
REG_COM_IRQ = 0x04
REG_DIV_IRQ = 0x05
REG_ERROR = 0x06
REG_STATUS1 = 0x07
REG_STATUS2 = 0x08
REG_FIFO_DATA = 0x09
REG_FIFO_LEVEL = 0x0A
REG_CONTROL = 0x0C
REG_BIT_FRAMING = 0x0D
REG_COLL = 0x0E
REG_MODE = 0x11
REG_TX_MODE = 0x12
REG_RX_MODE = 0x13
REG_TX_CONTROL = 0x14
REG_TX_ASK = 0x15
REG_CRC_RESULT_H = 0x21
REG_CRC_RESULT_L = 0x22
REG_MOD_WIDTH = 0x24
REG_RF_CFG = 0x26
REG_T_MODE = 0x2A
REG_T_PRESCALER = 0x2B
REG_T_RELOAD_H = 0x2C
REG_T_RELOAD_L = 0x2D
REG_VERSION = 0x37

KNOWN_VERSIONS = {
    0x91: "MFRC522 v1.0",
    0x92: "MFRC522 v2.0",
    0x88: "FM17522 (RC522 clone)",
    0x89: "FM17522E (RC522 clone)",
    0x90: "MFRC522 v0.0",
    0xB2: "FM17522 v2",
    0x18: "MFRC522 Clone (0x18)",
}


def compute_bcc(uid4: bytes) -> int:
    """Compute ISO14443-A Block Check Character (XOR of 4 UID bytes)."""
    if len(uid4) != 4:
        raise ValueError("BCC requires exactly 4 UID bytes")
    return uid4[0] ^ uid4[1] ^ uid4[2] ^ uid4[3]


class _ResetPinController:
    """Best-effort GPIO controller for MFRC522 RST (BCM GPIO22) across Pi OS versions."""

    def __init__(self, pin: int) -> None:
        self.pin = pin
        self.backend = "soft-reset"
        self._handle = None
        self._gpio_mod = None
        self._gpiod_req = None

    def init_high(self) -> str:
        # 1. Try RPi.GPIO (works with python3-rpi-lgpio on Bookworm/Trixie)
        try:
            import RPi.GPIO as GPIO  # type: ignore

            GPIO.setwarnings(False)
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.pin, GPIO.OUT, initial=GPIO.HIGH)
            self._gpio_mod = GPIO
            self.backend = "RPi.GPIO"
            return self.backend
        except Exception:
            pass

        # 2. Try lgpio directly
        try:
            import lgpio  # type: ignore

            h = lgpio.gpiochip_open(0)
            lgpio.gpio_claim_output(h, self.pin, 1)
            self._handle = (lgpio, h)
            self.backend = "lgpio"
            return self.backend
        except Exception:
            pass

        # 3. Try pinctrl CLI (built into Raspberry Pi OS Bookworm+)
        if shutil.which("pinctrl"):
            try:
                res = subprocess.run(
                    ["pinctrl", "set", str(self.pin), "op", "dh"],
                    capture_output=True,
                    timeout=1.5,
                    check=False,
                )
                if res.returncode == 0:
                    self.backend = "pinctrl"
                    return self.backend
            except Exception:
                pass

        self.backend = "soft-reset"
        return self.backend

    def pulse_reset(self) -> None:
        """Toggle RST LOW->HIGH to hard-reset the RC522 if GPIO is controlled."""
        try:
            if self.backend == "RPi.GPIO" and self._gpio_mod is not None:
                self._gpio_mod.output(self.pin, self._gpio_mod.LOW)
                time.sleep(0.01)
                self._gpio_mod.output(self.pin, self._gpio_mod.HIGH)
                time.sleep(0.05)
            elif self.backend == "lgpio" and self._handle is not None:
                lgpio, h = self._handle
                lgpio.gpio_write(h, self.pin, 0)
                time.sleep(0.01)
                lgpio.gpio_write(h, self.pin, 1)
                time.sleep(0.05)
            elif self.backend == "pinctrl":
                subprocess.run(["pinctrl", "set", str(self.pin), "op", "dl"], capture_output=True, timeout=1.5, check=False)
                time.sleep(0.01)
                subprocess.run(["pinctrl", "set", str(self.pin), "op", "dh"], capture_output=True, timeout=1.5, check=False)
                time.sleep(0.05)
        except Exception:
            pass

    def close(self) -> None:
        try:
            if self.backend == "lgpio" and self._handle is not None:
                lgpio, h = self._handle
                lgpio.gpiochip_close(h)
                self._handle = None
            elif self.backend == "RPi.GPIO" and self._gpio_mod is not None:
                self._gpio_mod.cleanup(self.pin)
                self._gpio_mod = None
        except Exception:
            pass


class MFRC522Driver(BaseNfcDriver):
    """Low-level SPI MFRC522 driver safe for Cardputer Zero shared SPI0 bus."""

    is_mock = False

    def __init__(
        self,
        spi_bus: int = 0,
        spi_device: int = 1,
        spi_speed_hz: int = 1_000_000,
        rst_pin: int = 22,
        antenna_gain: int = 4,
    ) -> None:
        self.spi_bus = spi_bus
        self.spi_device = spi_device
        self.spi_speed_hz = spi_speed_hz
        self.rst_pin = rst_pin
        self.antenna_gain = max(0, min(7, antenna_gain))
        self._spi = None
        self._rst = _ResetPinController(rst_pin)
        self._version: Optional[int] = None
        self._connected = False
        self._last_error = ""

    @property
    def spi_path(self) -> str:
        return f"/dev/spidev{self.spi_bus}.{self.spi_device}"

    def open(self) -> bool:
        self._connected = False
        self._last_error = ""
        try:
            import spidev  # type: ignore
        except ImportError:
            self._last_error = "python3-spidev is not installed"
            return False

        if not os.path.exists(self.spi_path):
            self._last_error = f"{self.spi_path} not found"
            return False

        try:
            self._rst.init_high()
            self._rst.pulse_reset()

            spi = spidev.SpiDev()
            spi.open(self.spi_bus, self.spi_device)
            spi.max_speed_hz = self.spi_speed_hz
            spi.mode = 0
            self._spi = spi

            self._init_chip()
            ver = self.read_reg(REG_VERSION)
            self._version = ver
            if ver in (0x00, 0xFF):
                self._last_error = f"RC522 did not respond (VersionReg=0x{ver:02X})"
                self._connected = False
                return False

            self._connected = True
            return True
        except Exception as exc:
            self._last_error = str(exc)
            self._connected = False
            return False

    def close(self) -> None:
        if self._spi is not None:
            try:
                self._antenna_off()
            except Exception:
                pass
            try:
                self._spi.close()
            except Exception:
                pass
            self._spi = None
        self._rst.close()
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected and self._spi is not None

    def diagnostics(self) -> HardwareDiagnostics:
        hints: List[str] = []
        spidev_exists = os.path.exists(self.spi_path)

        if self.spi_device == 0:
            hints.append("WARNING: spi_device=0 is the Cardputer Zero LCD! Switch to spi_device=1 (G7/CS1).")

        if not spidev_exists:
            hints.append(f"{self.spi_path} missing — enable SPI in raspi-config / config.txt.")
            return HardwareDiagnostics(
                backend="rc522",
                ok=False,
                spi_path=self.spi_path,
                spi_speed_hz=self.spi_speed_hz,
                rst_pin=self.rst_pin,
                rst_backend=self._rst.backend,
                antenna_gain=self.antenna_gain,
                error=self._last_error or f"{self.spi_path} not found",
                hints=hints,
            )

        ver = None
        err = self._last_error
        if self._spi is not None:
            try:
                ver = self.read_reg(REG_VERSION)
                self._version = ver
            except Exception as exc:
                err = str(exc)
        else:
            if self.open():
                ver = self._version
                err = ""
            else:
                ver = self._version
                err = self._last_error

        ok = ver is not None and ver not in (0x00, 0xFF)
        chip_name = KNOWN_VERSIONS.get(ver, f"Unknown (0x{ver:02X})") if ver is not None else "Not detected"

        if not ok:
            hints.extend([
                "Confirm red D1 LED on RC522 is lit (enable EXT 5V Rail in Cardputer Zero settings).",
                "Verify 3.3V regulator is inline between 5V OUT and RC522 3.3V (NEVER feed 5V directly!).",
                "Check Top Row wiring: RST->G22, SCK->G11, MOSI->G10, MISO->G9, SDA->G7 (CS1).",
                "Check MOSI (G10) and MISO (G9) are not swapped.",
            ])
        else:
            if self._rst.backend == "soft-reset":
                hints.append("Using software reset (GPIO22 not claimed); hardware is still fully functional.")
            if self.spi_speed_hz > 1_000_000:
                hints.append("If LCD flickers, lower spi_speed_hz to 1000000 (1 MHz) in Settings.")

        return HardwareDiagnostics(
            backend="rc522",
            ok=ok,
            spi_path=self.spi_path,
            spi_speed_hz=self.spi_speed_hz,
            rst_pin=self.rst_pin,
            rst_backend=self._rst.backend,
            version_byte=ver,
            chip_name=chip_name,
            antenna_gain=self.antenna_gain,
            error="" if ok else (err or "No response on SPI"),
            hints=hints,
        )

    # ------------------------------------------------------------------
    # Low-level register I/O
    # ------------------------------------------------------------------
    def write_reg(self, reg: int, val: int) -> None:
        assert self._spi is not None
        self._spi.xfer2([(reg << 1) & 0x7E, val & 0xFF])

    def read_reg(self, reg: int) -> int:
        assert self._spi is not None
        resp = self._spi.xfer2([((reg << 1) & 0x7E) | 0x80, 0x00])
        return resp[1]

    def set_bit_mask(self, reg: int, mask: int) -> None:
        self.write_reg(reg, self.read_reg(reg) | mask)

    def clear_bit_mask(self, reg: int, mask: int) -> None:
        self.write_reg(reg, self.read_reg(reg) & (~mask & 0xFF))

    def _soft_reset(self) -> None:
        self.write_reg(REG_COMMAND, PCD_RESETPHASE)
        time.sleep(0.05)

    def _init_chip(self) -> None:
        self._soft_reset()
        self.write_reg(REG_TX_MODE, 0x00)
        self.write_reg(REG_RX_MODE, 0x00)
        self.write_reg(REG_MOD_WIDTH, 0x26)
        # Timer: 25ms timeout (TPrescaler=0x0A9, TReload=0x03E8)
        self.write_reg(REG_T_MODE, 0x80)
        self.write_reg(REG_T_PRESCALER, 0xA9)
        self.write_reg(REG_T_RELOAD_H, 0x03)
        self.write_reg(REG_T_RELOAD_L, 0xE8)
        # Force 100% ASK modulation & preset CRC to 0x6363
        self.write_reg(REG_TX_ASK, 0x40)
        self.write_reg(REG_MODE, 0x3D)
        self.set_antenna_gain(self.antenna_gain)
        self._antenna_on()

    def _antenna_on(self) -> None:
        val = self.read_reg(REG_TX_CONTROL)
        if (val & 0x03) != 0x03:
            self.set_bit_mask(REG_TX_CONTROL, 0x03)

    def _antenna_off(self) -> None:
        self.clear_bit_mask(REG_TX_CONTROL, 0x03)

    def reset_rf_field(self) -> None:
        """Power-cycle the 13.56 MHz RF field to wake halted or stuck passive tags."""
        if not self.is_connected():
            return
        self.stop_crypto1()
        self._antenna_off()
        time.sleep(0.015)
        self._antenna_on()
        time.sleep(0.015)

    def set_antenna_gain(self, gain: int) -> None:
        self.antenna_gain = max(0, min(7, gain))
        if self._spi is not None:
            self.write_reg(REG_RF_CFG, (self.antenna_gain & 0x07) << 4)

    def _calculate_crc(self, data: List[int]) -> List[int]:
        self.clear_bit_mask(REG_DIV_IRQ, 0x04)
        self.set_bit_mask(REG_FIFO_LEVEL, 0x80)
        for byte in data:
            self.write_reg(REG_FIFO_DATA, byte)
        self.write_reg(REG_COMMAND, PCD_CALCCRC)
        for _ in range(255):
            if self.read_reg(REG_DIV_IRQ) & 0x04:
                break
        return [self.read_reg(REG_CRC_RESULT_L), self.read_reg(REG_CRC_RESULT_H)]

    def _to_card(
        self,
        command: int,
        send_data: List[int],
        tx_last_bits: int = 0,
    ) -> Tuple[bool, List[int], int]:
        back_data: List[int] = []
        back_bits = 0

        irq_en = 0x77 if command == PCD_TRANSCEIVE else (0x12 if command == PCD_AUTHENT else 0x00)
        wait_irq = 0x30 if command == PCD_TRANSCEIVE else (0x10 if command == PCD_AUTHENT else 0x00)

        self.write_reg(REG_COM_I_EN, irq_en | 0x80)
        self.clear_bit_mask(REG_COM_IRQ, 0x80)
        self.set_bit_mask(REG_FIFO_LEVEL, 0x80)
        self.write_reg(REG_COMMAND, PCD_IDLE)

        for byte in send_data:
            self.write_reg(REG_FIFO_DATA, byte)

        self.write_reg(REG_BIT_FRAMING, tx_last_bits & 0x07)
        self.write_reg(REG_COMMAND, command)
        if command == PCD_TRANSCEIVE:
            self.set_bit_mask(REG_BIT_FRAMING, 0x80)

        i = 2000
        n = 0
        while i > 0:
            n = self.read_reg(REG_COM_IRQ)
            if n & wait_irq:
                break
            if n & 0x01:  # Timer interrupt (timeout)
                break
            i -= 1

        self.clear_bit_mask(REG_BIT_FRAMING, 0x80)

        if i == 0 or (n & 0x01):
            return False, [], 0

        err = self.read_reg(REG_ERROR)
        if err & 0x1B:  # BufferOvfl, ParityErr, ProtocolErr
            return False, [], 0

        if command == PCD_TRANSCEIVE:
            fifo_len = self.read_reg(REG_FIFO_LEVEL)
            last_bits = self.read_reg(REG_CONTROL) & 0x07
            if last_bits != 0:
                back_bits = (fifo_len - 1) * 8 + last_bits
            else:
                back_bits = fifo_len * 8

            fifo_len = max(0, min(fifo_len, 64))
            for _ in range(fifo_len):
                back_data.append(self.read_reg(REG_FIFO_DATA))

        return True, back_data, back_bits

    # ------------------------------------------------------------------
    # ISO14443-A Tag Discovery & Selection (supports 4-byte & 7-byte UID)
    # ------------------------------------------------------------------
    def _request(self, req_mode: int) -> Optional[bytes]:
        self.stop_crypto1()
        ok, data, bits = self._to_card(PCD_TRANSCEIVE, [req_mode], tx_last_bits=7)
        if not ok or bits != 16 or len(data) != 2:
            return None
        return bytes(data)

    def _anticoll(self, cascade_cmd: int) -> Optional[List[int]]:
        self.clear_bit_mask(REG_COLL, 0x80)
        ok, data, _ = self._to_card(PCD_TRANSCEIVE, [cascade_cmd, 0x20], tx_last_bits=0)
        if not ok or len(data) != 5:
            return None
        bcc = data[0] ^ data[1] ^ data[2] ^ data[3]
        if bcc != data[4]:
            return None
        return data

    def _select(self, cascade_cmd: int, uid_5: List[int]) -> Optional[int]:
        buf = [cascade_cmd, 0x70] + uid_5[:5]
        buf += self._calculate_crc(buf)
        ok, data, bits = self._to_card(PCD_TRANSCEIVE, buf, tx_last_bits=0)
        if not ok or bits != 24 or len(data) < 1:
            return None
        return data[0]

    def poll_tag(self, wake_all: bool = False) -> Optional[Tuple[bytes, bytes, int]]:
        if not self.is_connected():
            return None

        atqa = self._request(PICC_REQALL if wake_all else PICC_REQIDL)
        if atqa is None:
            return None

        # Cascade Level 1
        cl1 = self._anticoll(PICC_ANTICOLL_CL1)
        if cl1 is None:
            return None
        sak = self._select(PICC_ANTICOLL_CL1, cl1)
        if sak is None:
            return None

        # Check Cascade Tag (0x88) for 7-byte UIDs (NTAG21x, Ultralight, DESFire)
        if cl1[0] == 0x88 and (sak & 0x04):
            cl2 = self._anticoll(PICC_ANTICOLL_CL2)
            if cl2 is None:
                return None
            sak2 = self._select(PICC_ANTICOLL_CL2, cl2)
            if sak2 is None:
                return None
            uid = bytes(cl1[1:4] + cl2[0:4])
            return uid, atqa, sak2

        uid = bytes(cl1[0:4])
        return uid, atqa, sak

    def halt(self) -> None:
        if not self.is_connected():
            return
        buf = [PICC_HALT, 0x00]
        buf += self._calculate_crc(buf)
        self._to_card(PCD_TRANSCEIVE, buf, tx_last_bits=0)
        self.stop_crypto1()

    def stop_crypto1(self) -> None:
        if self._spi is not None:
            self.clear_bit_mask(REG_STATUS2, 0x08)

    # ------------------------------------------------------------------
    # MIFARE Classic & NTAG Read / Write
    # ------------------------------------------------------------------
    def authenticate(
        self,
        key_type: str,
        block_addr: int,
        key: bytes,
        uid: bytes,
    ) -> bool:
        if not self.is_connected() or len(key) != 6 or len(uid) < 4:
            return False
        cmd = PICC_AUTHENT1A if key_type.upper() == "A" else PICC_AUTHENT1B
        buf = [cmd, block_addr] + list(key) + list(uid[-4:])
        ok, _, _ = self._to_card(PCD_AUTHENT, buf)
        if not ok:
            return False
        return bool(self.read_reg(REG_STATUS2) & 0x08)

    def read_block(self, block_addr: int) -> Optional[bytes]:
        if not self.is_connected():
            return None
        buf = [PICC_READ, block_addr & 0xFF]
        buf += self._calculate_crc(buf)
        ok, data, _ = self._to_card(PCD_TRANSCEIVE, buf)
        if not ok or len(data) < 16:
            return None
        return bytes(data[:16])

    def write_block(self, block_addr: int, data: bytes) -> bool:
        if not self.is_connected() or len(data) != 16:
            return False
        buf = [PICC_WRITE, block_addr & 0xFF]
        buf += self._calculate_crc(buf)
        ok, ack, bits = self._to_card(PCD_TRANSCEIVE, buf)
        if not ok or bits != 4 or (ack[0] & 0x0F) != 0x0A:
            return False

        payload = list(data)
        payload += self._calculate_crc(payload)
        ok, ack, bits = self._to_card(PCD_TRANSCEIVE, payload)
        return ok and bits == 4 and len(ack) >= 1 and (ack[0] & 0x0F) == 0x0A

    def write_page(self, page_addr: int, data: bytes) -> bool:
        """Write 4 bytes to an NTAG21x / MIFARE Ultralight page."""
        if not self.is_connected() or len(data) != 4:
            return False
        buf = [PICC_UL_WRITE, page_addr & 0xFF] + list(data)
        buf += self._calculate_crc(buf)
        ok, ack, bits = self._to_card(PCD_TRANSCEIVE, buf)
        return ok and bits == 4 and len(ack) >= 1 and (ack[0] & 0x0F) == 0x0A

    def magic_gen1a_unlock(self) -> bool:
        """Unlock Chinese Magic Gen1A UID-changeable MIFARE Classic cards."""
        if not self.is_connected():
            return False
        self.halt()
        ok1, ack1, bits1 = self._to_card(PCD_TRANSCEIVE, [0x40], tx_last_bits=7)
        if not ok1 or bits1 != 4 or not ack1 or (ack1[0] & 0x0F) != 0x0A:
            return False
        ok2, ack2, bits2 = self._to_card(PCD_TRANSCEIVE, [0x43], tx_last_bits=0)
        return ok2 and bits2 == 4 and bool(ack2) and (ack2[0] & 0x0F) == 0x0A
