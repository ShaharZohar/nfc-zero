"""Unit tests for YAML configuration load/save and Cardputer Zero SPI defaults."""

import tempfile
import unittest
from pathlib import Path

from nfc_zero.config import AppConfig, load_config, save_config


class TestConfig(unittest.TestCase):
    def test_cardputer_zero_safe_defaults(self):
        cfg = AppConfig()
        # Must default to SPI0 CE1 (G7) @ 1 MHz and GPIO22 RST to avoid LCD flicker
        self.assertEqual(cfg.hardware.spi_bus, 0)
        self.assertEqual(cfg.hardware.spi_device, 1)
        self.assertEqual(cfg.hardware.spi_speed_hz, 1_000_000)
        self.assertEqual(cfg.hardware.rst_pin, 22)

    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            cfg = AppConfig()
            cfg.hardware.mode = "mock"
            cfg.hardware.antenna_gain = 6
            cfg.ui.web_enabled = True
            cfg.ui.web_port = 9090
            save_config(cfg, path)

            loaded = load_config(path)
            self.assertEqual(loaded.hardware.mode, "mock")
            self.assertEqual(loaded.hardware.antenna_gain, 6)
            self.assertTrue(loaded.ui.web_enabled)
            self.assertEqual(loaded.ui.web_port, 9090)


if __name__ == "__main__":
    unittest.main()
