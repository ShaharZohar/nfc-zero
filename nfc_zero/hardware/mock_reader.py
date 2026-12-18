"""Mock / Demo RC522 backend for offline testing on macOS or without hardware."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .base import BaseNfcDriver, HardwareDiagnostics
from .mfrc522 import compute_bcc


@dataclass
class VirtualTag:
    name: str
    uid: bytes
    atqa: bytes
    sak: int
    memory_type: str  # "mifare_1k" | "ntag215"
    blocks: Dict[int, bytearray] = field(default_factory=dict)
    magic_gen2: bool = False
    magic_gen1a: bool = False


def _make_sample_mifare_1k(
    name: str = "Office Keyfob (MIFARE 1K)",
    uid: bytes = bytes.fromhex("DEADBEEF"),
    magic_gen2: bool = False,
    magic_gen1a: bool = False,
) -> VirtualTag:
    blocks: Dict[int, bytearray] = {}
    bcc = compute_bcc(uid)
    # Block 0: Manufacturer block (UID + BCC + SAK + ATQA + mfg bytes)
    blocks[0] = bytearray(uid + bytes([bcc, 0x08, 0x04, 0x00, 0x62, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69]))
    default_trailer = bytes.fromhex("FFFFFFFFFFFF" + "FF078069" + "FFFFFFFFFFFF")
    for blk in range(1, 64):
        if blk % 4 == 3:
            blocks[blk] = bytearray(default_trailer)
        else:
            blocks[blk] = bytearray(16)
    # Put a recognizable ASCII string in Sector 1 Block 4
    blocks[4][:16] = b"CARDPUTER-ZERO  "
    blocks[5][:16] = b"ACCESS-LEVEL-01 "
    return VirtualTag(
        name=name,
        uid=uid,
        atqa=bytes([0x04, 0x00]),
        sak=0x08,
        memory_type="mifare_1k",
        blocks=blocks,
        magic_gen2=magic_gen2,
        magic_gen1a=magic_gen1a,
    )


def _make_sample_ntag215(
    name: str = "Smart Poster (NTAG215)",
    uid: bytes = bytes.fromhex("04A1B2C3D4E580"),
) -> VirtualTag:
    # 135 pages (0..134) of 4 bytes each
    pages: Dict[int, bytearray] = {p: bytearray(4) for p in range(135)}
    pages[0] = bytearray([uid[0], uid[1], uid[2], uid[0] ^ uid[1] ^ uid[2] ^ 0x88])
    pages[1] = bytearray([uid[3], uid[4], uid[5], uid[6]])
    pages[2] = bytearray([uid[3] ^ uid[4] ^ uid[5] ^ uid[6], 0x48, 0x00, 0x00])
    # Capability Container (CC) for NTAG215: E1 10 3E 00
    pages[3] = bytearray([0xE1, 0x10, 0x3E, 0x00])
    # Pre-populate an NDEF URI record: https://docs.m5stack.com
    payload = b"\x04docs.m5stack.com"  # 0x04 = https://
    ndef_msg = bytes([0xD1, 0x01, len(payload), ord("U")]) + payload
    tlv = bytes([0x03, len(ndef_msg)]) + ndef_msg + b"\xFE"
    for idx in range(0, len(tlv), 4):
        chunk = tlv[idx : idx + 4].ljust(4, b"\x00")
        pages[4 + idx // 4] = bytearray(chunk)
    return VirtualTag(
        name=name,
        uid=uid,
        atqa=bytes([0x44, 0x00]),
        sak=0x00,
        memory_type="ntag215",
        blocks=pages,
    )


class MockRC522Driver(BaseNfcDriver):
    """In-memory virtual RC522 reader with switchable virtual tags."""

    is_mock = True

    def __init__(self, spi_bus: int = 0, spi_device: int = 1, spi_speed_hz: int = 1_000_000, rst_pin: int = 22) -> None:
        self.spi_bus = spi_bus
        self.spi_device = spi_device
        self.spi_speed_hz = spi_speed_hz
        self.rst_pin = rst_pin
        self.antenna_gain = 4
        self._opened = False
        self._gen1a_unlocked = False
        self._authed_sector: Optional[int] = None
        self.virtual_tags: List[VirtualTag] = [
            _make_sample_ntag215(),
            _make_sample_mifare_1k(),
            _make_sample_mifare_1k(
                name="Blank Magic CUID (Gen2)",
                uid=bytes.fromhex("11223344"),
                magic_gen2=True,
                magic_gen1a=True,
            ),
        ]
        # Clear user data on the blank magic card
        self.virtual_tags[2].blocks[4] = bytearray(16)
        self.virtual_tags[2].blocks[5] = bytearray(16)
        self._active_idx = 0

    @property
    def active_tag(self) -> VirtualTag:
        return self.virtual_tags[self._active_idx]

    def select_virtual_tag(self, index: int) -> VirtualTag:
        self._active_idx = index % len(self.virtual_tags)
        self._gen1a_unlocked = False
        self._authed_sector = None
        return self.active_tag

    def open(self) -> bool:
        self._opened = True
        return True

    def close(self) -> None:
        self._opened = False

    def is_connected(self) -> bool:
        return self._opened

    def diagnostics(self) -> HardwareDiagnostics:
        return HardwareDiagnostics(
            backend="mock",
            ok=True,
            spi_path=f"/dev/spidev{self.spi_bus}.{self.spi_device} (simulated)",
            spi_speed_hz=self.spi_speed_hz,
            rst_pin=self.rst_pin,
            rst_backend="mock",
            version_byte=0x92,
            chip_name="MFRC522 v2.0 (Demo Simulator)",
            antenna_gain=self.antenna_gain,
            hints=[
                f"Active virtual tag: {self.active_tag.name} ({self.active_tag.uid.hex(':').upper()})",
                "Switch virtual tags in Read/Clone screens or turn off Demo Mode in Settings on Cardputer Zero.",
            ],
        )

    def set_antenna_gain(self, gain: int) -> None:
        self.antenna_gain = max(0, min(7, gain))

    def poll_tag(self, wake_all: bool = False) -> Optional[Tuple[bytes, bytes, int]]:
        if not self._opened:
            return None
        tag = self.active_tag
        return bytes(tag.uid), bytes(tag.atqa), tag.sak

    def halt(self) -> None:
        self._authed_sector = None
        self._gen1a_unlocked = False

    def stop_crypto1(self) -> None:
        self._authed_sector = None

    def authenticate(self, key_type: str, block_addr: int, key: bytes, uid: bytes) -> bool:
        tag = self.active_tag
        if tag.memory_type != "mifare_1k":
            return False
        sector = block_addr // 4
        trailer = tag.blocks.get(sector * 4 + 3)
        if trailer is None:
            return False
        expected = bytes(trailer[:6]) if key_type.upper() == "A" else bytes(trailer[10:16])
        if key == expected:
            self._authed_sector = sector
            return True
        return False

    def read_block(self, block_addr: int) -> Optional[bytes]:
        tag = self.active_tag
        if tag.memory_type == "mifare_1k":
            blk = tag.blocks.get(block_addr)
            return bytes(blk) if blk is not None else None
        # NTAG: read 4 consecutive pages (16 bytes)
        out = bytearray()
        for p in range(block_addr, block_addr + 4):
            page = tag.blocks.get(p)
            if page is None:
                return None
            out.extend(page)
        return bytes(out)

    def write_block(self, block_addr: int, data: bytes) -> bool:
        if len(data) != 16:
            return False
        tag = self.active_tag
        if tag.memory_type != "mifare_1k":
            return False
        if block_addr == 0:
            if not (tag.magic_gen2 or (tag.magic_gen1a and self._gen1a_unlocked)):
                return False
            tag.blocks[0] = bytearray(data)
            tag.uid = bytes(data[:4])
            return True
        if block_addr not in tag.blocks:
            return False
        tag.blocks[block_addr] = bytearray(data)
        return True

    def write_page(self, page_addr: int, data: bytes) -> bool:
        if len(data) != 4:
            return False
        tag = self.active_tag
        if tag.memory_type != "ntag215":
            return False
        if page_addr < 4 or page_addr >= 130:
            return False
        tag.blocks[page_addr] = bytearray(data)
        return True

    def magic_gen1a_unlock(self) -> bool:
        if self.active_tag.magic_gen1a:
            self._gen1a_unlocked = True
            return True
        return False
