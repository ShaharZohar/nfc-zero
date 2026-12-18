"""Hardware driver interface for RC522 and Mock/Demo backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class HardwareDiagnostics:
    backend: str
    ok: bool
    spi_path: str
    spi_speed_hz: int
    rst_pin: int
    rst_backend: str
    version_byte: Optional[int] = None
    chip_name: str = "Unknown"
    antenna_gain: int = 4
    error: str = ""
    hints: List[str] = field(default_factory=list)


class BaseNfcDriver(ABC):
    """Common low-level interface shared by MFRC522Driver and MockRC522Driver."""

    is_mock: bool = False

    @abstractmethod
    def open(self) -> bool:
        """Initialize the reader hardware. Returns True if chip responds."""

    @abstractmethod
    def close(self) -> None:
        """Release SPI/GPIO resources cleanly."""

    @abstractmethod
    def is_connected(self) -> bool:
        """Return True if the reader is initialized and responding."""

    @abstractmethod
    def diagnostics(self) -> HardwareDiagnostics:
        """Run a non-destructive hardware check and return structured results."""

    @abstractmethod
    def set_antenna_gain(self, gain: int) -> None:
        """Set RxGain level (0..7)."""

    def reset_rf_field(self) -> None:
        """Briefly power-cycle the 13.56 MHz RF field to reset halted/stuck tags."""
        return None

    @abstractmethod
    def poll_tag(self, wake_all: bool = False) -> Optional[Tuple[bytes, bytes, int]]:
        """Detect and select an ISO14443-A tag.

        Returns (uid_bytes, atqa_bytes, sak_byte) or None if no tag in field.
        """

    @abstractmethod
    def halt(self) -> None:
        """Send HLTA to put the currently selected tag to sleep."""

    @abstractmethod
    def stop_crypto1(self) -> None:
        """Clear MFCrypto1On bit after MIFARE Classic authentication."""

    @abstractmethod
    def authenticate(
        self,
        key_type: str,
        block_addr: int,
        key: bytes,
        uid: bytes,
    ) -> bool:
        """Authenticate a MIFARE Classic block with Key 'A' or 'B'."""

    @abstractmethod
    def read_block(self, block_addr: int) -> Optional[bytes]:
        """Read 16 bytes (1 MIFARE block or 4 NTAG/Ultralight pages)."""

    @abstractmethod
    def write_block(self, block_addr: int, data: bytes) -> bool:
        """Write 16 bytes to a MIFARE Classic block."""

    @abstractmethod
    def write_page(self, page_addr: int, data: bytes) -> bool:
        """Write 4 bytes to an NTAG / MIFARE Ultralight page (cmd 0xA2)."""

    @abstractmethod
    def magic_gen1a_unlock(self) -> bool:
        """Send Chinese Magic Gen1A backdoor unlock sequence (0x40 7-bit, 0x43 8-bit)."""
