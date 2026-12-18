"""YAML configuration loader and serializer for NFC-ZERO."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import yaml

DEFAULT_MIFARE_KEYS: List[str] = [
    "FFFFFFFFFFFF",
    "A0A1A2A3A4A5",
    "D3F7D3F7D3F7",
    "000000000000",
    "B0B1B2B3B4B5",
    "4D3A99C351DD",
    "1A982C7E459A",
    "AABBCCDDEEFF",
]


@dataclass
class HardwareConfig:
    mode: str = "auto"           # auto | rc522 | mock
    spi_bus: int = 0
    spi_device: int = 1          # CS1 (G7) — NEVER 0 (built-in LCD)
    spi_speed_hz: int = 1000000  # 1 MHz avoids SPI0 bus crosstalk with LCD
    rst_pin: int = 22            # BCM GPIO22 (Top Row, Pin 3)
    antenna_gain: int = 4        # 0..7 (4 = 33 dB)
    poll_interval_ms: int = 150


@dataclass
class NfcConfig:
    default_keys: List[str] = field(default_factory=lambda: list(DEFAULT_MIFARE_KEYS))
    verify_writes: bool = True
    protect_sector_trailers: bool = True


@dataclass
class StorageConfig:
    tags_dir: str = "tags"


@dataclass
class UiConfig:
    tui_enabled: bool = True
    web_enabled: bool = False
    web_host: str = "0.0.0.0"
    web_port: int = 8080


@dataclass
class AppConfig:
    hardware: HardwareConfig = field(default_factory=HardwareConfig)
    nfc: NfcConfig = field(default_factory=NfcConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    ui: UiConfig = field(default_factory=UiConfig)


def _merge_dataclass(cls, data: Dict[str, Any]):
    defaults = asdict(cls())
    merged = {k: data.get(k, v) for k, v in defaults.items()}
    return cls(**merged)


def load_config(path: str | Path = "config.yaml") -> AppConfig:
    cfg_path = Path(path)
    if not cfg_path.exists():
        return AppConfig()
    with cfg_path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return AppConfig(
        hardware=_merge_dataclass(HardwareConfig, raw.get("hardware", {})),
        nfc=_merge_dataclass(NfcConfig, raw.get("nfc", {})),
        storage=_merge_dataclass(StorageConfig, raw.get("storage", {})),
        ui=_merge_dataclass(UiConfig, raw.get("ui", {})),
    )


def save_config(cfg: AppConfig, path: str | Path = "config.yaml") -> None:
    cfg_path = Path(path)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with cfg_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(asdict(cfg), f, sort_keys=False)
