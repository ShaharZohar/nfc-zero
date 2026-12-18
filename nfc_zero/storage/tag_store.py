"""Persistent JSON Tag Vault + Flipper Zero (.nfc) exporter/importer."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from ..nfc.models import TagDump, TagInfo
from ..nfc.ndef import extract_ndef_from_type2


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip()).strip("_").lower()
    return slug[:32] or "tag"


class TagStore:
    """Manages saved NFC tag dumps in JSON format under `tags/`."""

    def __init__(self, base_dir: str | Path = "tags") -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save(self, dump: TagDump, label: Optional[str] = None) -> Path:
        if label is not None:
            dump.label = label.strip()
        if not dump.label:
            dump.label = f"{dump.info.tag_type} ({dump.info.uid})"
        uid_clean = dump.info.uid.replace(":", "")
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = dump.filename or f"{_slugify(dump.label)}_{uid_clean}_{ts}.json"
        if not fname.endswith(".json"):
            fname += ".json"
        dump.filename = fname
        path = self.base_dir / fname
        with path.open("w", encoding="utf-8") as f:
            json.dump(dump.to_dict(), f, indent=2)
        return path

    def list_tags(self) -> List[TagDump]:
        dumps: List[TagDump] = []
        if not self.base_dir.exists():
            return dumps
        for path in sorted(self.base_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                with path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                dumps.append(TagDump.from_dict(data, filename=path.name))
            except Exception:
                continue
        return dumps

    def load(self, filename: str) -> Optional[TagDump]:
        safe_name = Path(filename).name
        path = self.base_dir / safe_name
        if not path.exists():
            return None
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return TagDump.from_dict(data, filename=safe_name)

    def delete(self, filename: str) -> bool:
        safe_name = Path(filename).name
        path = self.base_dir / safe_name
        if path.exists():
            path.unlink()
            return True
        return False

    # ------------------------------------------------------------------
    # Flipper Zero .nfc Interop (Export & Import)
    # ------------------------------------------------------------------
    def export_flipper_nfc(self, dump: TagDump) -> str:
        """Format a TagDump as a Flipper Zero compatible .nfc text file."""
        uid_spaced = dump.info.uid.replace(":", " ")
        atqa_spaced = dump.info.atqa.replace(":", " ")
        lines = [
            "Filetype: Flipper NFC device",
            "Version: 4",
            f"# Exported by NFC-ZERO ({dump.label or dump.info.tag_type})",
        ]
        if dump.info.memory_family == "mifare_classic":
            lines.extend([
                "Device type: Mifare Classic",
                f"UID: {uid_spaced}",
                f"ATQA: {atqa_spaced}",
                f"SAK: {dump.info.sak}",
                f"Mifare Classic type: {'4K' if dump.info.total_units > 64 else '1K'}",
                "Data format version: 2",
            ])
            for blk_idx in sorted(int(k) for k in dump.memory.keys()):
                raw = dump.memory[str(blk_idx)]
                spaced = " ".join(raw[i : i + 2] for i in range(0, len(raw), 2))
                lines.append(f"Block {blk_idx}: {spaced}")
        else:
            lines.extend([
                f"Device type: {dump.info.tag_type}",
                f"UID: {uid_spaced}",
                f"ATQA: {atqa_spaced}",
                f"SAK: {dump.info.sak}",
                f"Pages total: {dump.info.total_units or len(dump.memory)}",
                f"Pages read: {len(dump.memory)}",
            ])
            for p_idx in sorted(int(k) for k in dump.memory.keys()):
                raw = dump.memory[str(p_idx)]
                spaced = " ".join(raw[i : i + 2] for i in range(0, len(raw), 2))
                lines.append(f"Page {p_idx}: {spaced}")
        return "\n".join(lines) + "\n"

    def import_flipper_nfc(self, content: str, label: str = "") -> TagDump:
        """Parse a Flipper Zero .nfc text file into a TagDump."""
        dev_type = "ISO14443-A"
        uid = ""
        atqa = "00:00"
        sak = "00"
        memory: Dict[str, str] = {}
        unit_name = "block"

        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            k, v = [p.strip() for p in line.split(":", 1)]
            if k == "Device type":
                dev_type = v
            elif k == "UID":
                uid = ":".join(v.upper().split())
            elif k == "ATQA":
                atqa = ":".join(v.upper().split())
            elif k == "SAK":
                sak = v.upper().replace(" ", "")[:2]
            elif k.startswith("Block "):
                idx = k.split()[1]
                memory[idx] = "".join(v.upper().split())
                unit_name = "block"
            elif k.startswith("Page "):
                idx = k.split()[1]
                memory[idx] = "".join(v.upper().split())
                unit_name = "page"

        is_mifare = "mifare classic" in dev_type.lower() or unit_name == "block"
        family = "mifare_classic" if is_mifare else "ntag_ultralight"
        ndef = []
        if family == "ntag_ultralight":
            buf = bytearray()
            for p in sorted(int(x) for x in memory.keys()):
                if p >= 4:
                    try:
                        buf.extend(bytes.fromhex(memory[str(p)]))
                    except ValueError:
                        pass
            ndef = extract_ndef_from_type2(bytes(buf))

        uid_bytes_len = len(uid.split(":")) if uid else 4
        info = TagInfo(
            uid=uid or "00:00:00:00",
            atqa=atqa,
            sak=sak,
            tag_type=dev_type,
            memory_family=family,
            uid_size=uid_bytes_len,
            capacity_bytes=len(memory) * (16 if is_mifare else 4),
            total_units=len(memory),
            unit_name="block" if is_mifare else "page",
        )
        return TagDump(
            info=info,
            label=label or f"Imported {dev_type}",
            memory=memory,
            ndef_records=ndef,
        )
