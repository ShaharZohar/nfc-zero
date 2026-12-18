"""Data models for NFC tags, memory dumps, write and clone operations."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


@dataclass
class NdefRecordView:
    record_type: str   # "text" | "uri" | "raw"
    value: str
    lang: str = ""
    tnf: int = 1
    raw_type: str = ""


@dataclass
class TagInfo:
    uid: str                        # Colon-separated uppercase hex, e.g. "DE:AD:BE:EF"
    atqa: str                       # e.g. "04:00"
    sak: str                        # e.g. "08"
    tag_type: str                   # e.g. "MIFARE Classic 1K", "NTAG215", "MIFARE Ultralight"
    memory_family: str              # "mifare_classic" | "ntag_ultralight" | "unknown"
    uid_size: int                   # 4 or 7
    capacity_bytes: int = 0
    total_units: int = 0            # 64 blocks (MIFARE 1K) or 45/135/231 pages (NTAG)
    unit_name: str = "block"        # "block" or "page"
    scanned_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))


@dataclass
class TagDump:
    info: TagInfo
    label: str = ""
    notes: str = ""
    # Maps string block/page index ("0", "1", ...) -> uppercase hex string (32 chars for block, 8 chars for page)
    memory: Dict[str, str] = field(default_factory=dict)
    keys_found: Dict[str, Dict[str, str]] = field(default_factory=dict)  # sector -> {"A": hex, "B": hex}
    ndef_records: List[NdefRecordView] = field(default_factory=list)
    filename: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "info": asdict(self.info),
            "label": self.label,
            "notes": self.notes,
            "memory": self.memory,
            "keys_found": self.keys_found,
            "ndef_records": [asdict(r) for r in self.ndef_records],
            "filename": self.filename,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], filename: str = "") -> "TagDump":
        info = TagInfo(**data["info"])
        ndef = [NdefRecordView(**r) for r in data.get("ndef_records", [])]
        return cls(
            info=info,
            label=data.get("label", ""),
            notes=data.get("notes", ""),
            memory={str(k): str(v).upper() for k, v in data.get("memory", {}).items()},
            keys_found=data.get("keys_found", {}),
            ndef_records=ndef,
            filename=filename or data.get("filename", ""),
        )


@dataclass
class OperationResult:
    ok: bool
    message: str
    written: int = 0
    skipped: int = 0
    failed: int = 0
    verified: bool = False
    details: List[str] = field(default_factory=list)
    tag_info: Optional[TagInfo] = None
