"""Hardware backend factory for NFC-ZERO."""

from __future__ import annotations

from ..config import HardwareConfig
from .base import BaseNfcDriver, HardwareDiagnostics
from .mfrc522 import MFRC522Driver, compute_bcc
from .mock_reader import MockRC522Driver


def create_driver(cfg: HardwareConfig) -> BaseNfcDriver:
    """Create the configured RC522 or Mock driver.

    In 'auto' mode, attempts to open real MFRC522 on /dev/spidev{bus}.{device},
    falling back to MockRC522Driver if spidev/hardware is unavailable.
    """
    mode = (cfg.mode or "auto").lower()
    if mode == "mock":
        drv = MockRC522Driver(
            spi_bus=cfg.spi_bus,
            spi_device=cfg.spi_device,
            spi_speed_hz=cfg.spi_speed_hz,
            rst_pin=cfg.rst_pin,
        )
        drv.open()
        return drv

    hw = MFRC522Driver(
        spi_bus=cfg.spi_bus,
        spi_device=cfg.spi_device,
        spi_speed_hz=cfg.spi_speed_hz,
        rst_pin=cfg.rst_pin,
        antenna_gain=cfg.antenna_gain,
    )
    if mode == "rc522":
        hw.open()
        return hw

    # auto mode
    if hw.open():
        return hw
    hw.close()
    mock = MockRC522Driver(
        spi_bus=cfg.spi_bus,
        spi_device=cfg.spi_device,
        spi_speed_hz=cfg.spi_speed_hz,
        rst_pin=cfg.rst_pin,
    )
    mock.open()
    return mock


__all__ = [
    "BaseNfcDriver",
    "HardwareDiagnostics",
    "MFRC522Driver",
    "MockRC522Driver",
    "compute_bcc",
    "create_driver",
]
