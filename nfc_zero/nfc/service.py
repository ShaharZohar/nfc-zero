"""High-level thread-safe NFC Reader, Writer & Cloner service."""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from ..config import AppConfig
from ..hardware import BaseNfcDriver, HardwareDiagnostics, compute_bcc, create_driver
from .models import OperationResult, TagDump, TagInfo
from .ndef import encode_ndef_text, encode_ndef_uri, extract_ndef_from_type2, wrap_type2_tlv

# Map CC byte 2 (memory size * 8 bytes) to NTAG variant & total pages
NTAG_CC_MAP: Dict[int, Tuple[str, int, int]] = {
    0x12: ("NTAG213", 144, 45),
    0x3E: ("NTAG215", 504, 135),
    0x6D: ("NTAG216", 888, 231),
    0x06: ("MIFARE Ultralight", 48, 16),
}


def format_hex_colon(data: bytes) -> str:
    return ":".join(f"{b:02X}" for b in data)


def identify_tag_type(uid: bytes, atqa: bytes, sak: int) -> Tuple[str, str, int, int, str]:
    """Return (tag_type, memory_family, capacity_bytes, total_units, unit_name)."""
    if sak == 0x08:
        return ("MIFARE Classic 1K", "mifare_classic", 1024, 64, "block")
    if sak == 0x18:
        return ("MIFARE Classic 4K", "mifare_classic", 4096, 256, "block")
    if sak == 0x09:
        return ("MIFARE Mini", "mifare_classic", 320, 20, "block")
    if sak == 0x00:
        return ("NTAG / Ultralight", "ntag_ultralight", 144, 45, "page")
    if sak == 0x20:
        return ("MIFARE DESFire / ISO14443-4", "unknown", 0, 0, "block")
    if sak == 0x88:
        return ("MIFARE Classic 1K (Infineon)", "mifare_classic", 1024, 64, "block")
    return (f"ISO14443-A (SAK 0x{sak:02X})", "unknown", 0, 0, "block")


class NfcService:
    """Thread-safe coordinator for RC522 hardware operations."""

    def __init__(self, cfg: AppConfig, driver: Optional[BaseNfcDriver] = None) -> None:
        self.cfg = cfg
        self._lock = threading.RLock()
        self.driver: BaseNfcDriver = driver if driver is not None else create_driver(cfg.hardware)
        self.last_dump: Optional[TagDump] = None

    def reload_driver(self) -> HardwareDiagnostics:
        with self._lock:
            try:
                self.driver.close()
            except Exception:
                pass
            self.driver = create_driver(self.cfg.hardware)
            return self.driver.diagnostics()

    def close(self) -> None:
        with self._lock:
            self.driver.close()

    def diagnostics(self) -> HardwareDiagnostics:
        with self._lock:
            return self.driver.diagnostics()

    def _parsed_keys(self) -> List[bytes]:
        out: List[bytes] = []
        for k in self.cfg.nfc.default_keys:
            clean = k.replace(":", "").replace(" ", "").strip()
            if len(clean) == 12:
                try:
                    out.append(bytes.fromhex(clean))
                except ValueError:
                    pass
        if not out:
            out.append(bytes.fromhex("FFFFFFFFFFFF"))
        return out

    # ------------------------------------------------------------------
    # Quick Poll & Full Tag Read / Dump
    # ------------------------------------------------------------------
    def _poll_reliable(self, attempts: int = 4, delay_sec: float = 0.04) -> Optional[Tuple[bytes, bytes, int]]:
        """Try both REQA (0x26) and WUPA (0x52), cycling the RF field if needed."""
        for i in range(max(1, attempts)):
            res = self.driver.poll_tag(wake_all=False)
            if res is not None:
                return res
            res = self.driver.poll_tag(wake_all=True)
            if res is not None:
                return res
            if i + 1 < attempts and not self.driver.is_mock:
                # Power-cycle RF field on retry to wake halted/stuck tags cleanly
                self.driver.reset_rf_field()
                time.sleep(delay_sec)
        return None

    def quick_scan(self) -> Optional[TagInfo]:
        """Detect a tag and identify its UID, ATQA, SAK, and type."""
        with self._lock:
            res = self._poll_reliable(attempts=1)
            if res is None:
                return None
            uid, atqa, sak = res
            tag_type, family, cap, units, unit_name = identify_tag_type(uid, atqa, sak)

            # Refine NTAG213/215/216 using Capability Container (Page 3)
            if family == "ntag_ultralight":
                p0_3 = self.driver.read_block(0)
                if p0_3 and len(p0_3) == 16 and p0_3[12] == 0xE1:
                    cc_size = p0_3[14]
                    if cc_size in NTAG_CC_MAP:
                        tag_type, cap, units = NTAG_CC_MAP[cc_size]
            self.driver.halt()
            return TagInfo(
                uid=format_hex_colon(uid),
                atqa=format_hex_colon(atqa),
                sak=f"{sak:02X}",
                tag_type=tag_type,
                memory_family=family,
                uid_size=len(uid),
                capacity_bytes=cap,
                total_units=units,
                unit_name=unit_name,
            )

    def read_full_dump(
        self,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> Optional[TagDump]:
        """Read tag metadata + full readable memory + decode NDEF."""
        with self._lock:
            res = self._poll_reliable(attempts=4)
            if res is None:
                return None
            uid, atqa, sak = res
            tag_type, family, cap, units, unit_name = identify_tag_type(uid, atqa, sak)
            memory: Dict[str, str] = {}
            keys_found: Dict[str, Dict[str, str]] = {}
            ndef_records = []

            if family == "ntag_ultralight":
                p0_3 = self.driver.read_block(0)
                if p0_3 and len(p0_3) == 16 and p0_3[12] == 0xE1:
                    cc_size = p0_3[14]
                    if cc_size in NTAG_CC_MAP:
                        tag_type, cap, units = NTAG_CC_MAP[cc_size]

                if progress_cb:
                    progress_cb(f"Reading {tag_type} ({units} pages)...")
                page = 0
                while page < units:
                    chunk = self.driver.read_block(page)
                    if chunk is None or len(chunk) < 16:
                        break
                    for offset in range(4):
                        p_idx = page + offset
                        if p_idx < units:
                            memory[str(p_idx)] = chunk[offset * 4 : (offset + 1) * 4].hex().upper()
                    page += 4

                # Extract NDEF from user pages (starting at page 4)
                user_buf = bytearray()
                max_user_page = max(4, units - 5)
                for p_idx in range(4, max_user_page):
                    hex_p = memory.get(str(p_idx))
                    if hex_p:
                        user_buf.extend(bytes.fromhex(hex_p))
                ndef_records = extract_ndef_from_type2(bytes(user_buf))

            elif family == "mifare_classic":
                keys = self._parsed_keys()
                num_sectors = 16 if units == 64 else (5 if units == 20 else 40)
                for sector in range(num_sectors):
                    if progress_cb:
                        progress_cb(f"Reading sector {sector + 1}/{num_sectors}...")
                    first_blk = sector * 4 if sector < 32 else 128 + (sector - 32) * 16
                    blk_count = 4 if sector < 32 else 16
                    trailer_blk = first_blk + blk_count - 1

                    authed = False
                    found_a = ""
                    found_b = ""
                    for key in keys:
                        if self.driver.authenticate("A", trailer_blk, key, uid):
                            authed = True
                            found_a = key.hex().upper()
                            break
                        # Re-select tag after failed auth (MIFARE halts on bad auth)
                        self.driver.stop_crypto1()
                        re_res = self.driver.poll_tag(wake_all=True)
                        if re_res is None:
                            break
                    if not authed:
                        for key in keys:
                            if self.driver.authenticate("B", trailer_blk, key, uid):
                                authed = True
                                found_b = key.hex().upper()
                                break
                            self.driver.stop_crypto1()
                            re_res = self.driver.poll_tag(wake_all=True)
                            if re_res is None:
                                break

                    if authed:
                        if found_a or found_b:
                            keys_found[str(sector)] = {}
                            if found_a:
                                keys_found[str(sector)]["A"] = found_a
                            if found_b:
                                keys_found[str(sector)]["B"] = found_b
                        for b_idx in range(first_blk, first_blk + blk_count):
                            blk_data = self.driver.read_block(b_idx)
                            if blk_data is not None:
                                # Reconstruct known Key A in trailer (Key A reads back as 000000000000)
                                if b_idx == trailer_blk and found_a:
                                    blk_data = bytes.fromhex(found_a) + blk_data[6:]
                                memory[str(b_idx)] = blk_data.hex().upper()
                self.driver.stop_crypto1()

            self.driver.halt()
            info = TagInfo(
                uid=format_hex_colon(uid),
                atqa=format_hex_colon(atqa),
                sak=f"{sak:02X}",
                tag_type=tag_type,
                memory_family=family,
                uid_size=len(uid),
                capacity_bytes=cap,
                total_units=units,
                unit_name=unit_name,
            )
            dump = TagDump(
                info=info,
                memory=memory,
                keys_found=keys_found,
                ndef_records=ndef_records,
            )
            self.last_dump = dump
            return dump

    # ------------------------------------------------------------------
    # Write NDEF (Text / URI) to NTAG / MIFARE Ultralight
    # ------------------------------------------------------------------
    def write_ndef_text(self, text: str, lang: str = "en") -> OperationResult:
        ndef_bytes = encode_ndef_text(text, lang=lang)
        return self._write_ndef_type2(ndef_bytes, f"NDEF Text '{text[:24]}'")

    def write_ndef_uri(self, uri: str) -> OperationResult:
        ndef_bytes = encode_ndef_uri(uri)
        return self._write_ndef_type2(ndef_bytes, f"NDEF URI '{uri[:28]}'")

    def _write_ndef_type2(self, ndef_bytes: bytes, desc: str) -> OperationResult:
        tlv = wrap_type2_tlv(ndef_bytes)
        pages_needed = len(tlv) // 4
        with self._lock:
            res = self._poll_reliable(attempts=6)
            if res is None:
                return OperationResult(ok=False, message="No tag detected. Hold an NTAG/Ultralight tag on the coil.")
            uid, atqa, sak = res
            tag_type, family, cap, units, unit_name = identify_tag_type(uid, atqa, sak)
            if family != "ntag_ultralight":
                self.driver.halt()
                return OperationResult(
                    ok=False,
                    message=f"NDEF write requires NTAG/Ultralight (detected {tag_type}). Use Raw Block Write for MIFARE Classic.",
                )

            p0_3 = self.driver.read_block(0)
            if p0_3 and len(p0_3) == 16 and p0_3[12] == 0xE1:
                cc_size = p0_3[14]
                if cc_size in NTAG_CC_MAP:
                    tag_type, cap, units = NTAG_CC_MAP[cc_size]

            max_user_pages = max(0, units - 9)  # Exclude pages 0..3 and last 5 config/lock pages
            if pages_needed > max_user_pages:
                self.driver.halt()
                return OperationResult(
                    ok=False,
                    message=f"Payload too large ({len(tlv)}B > {max_user_pages * 4}B on {tag_type}).",
                )

            written = 0
            failed = 0
            for i in range(pages_needed):
                page_idx = 4 + i
                chunk = tlv[i * 4 : (i + 1) * 4]
                if self.driver.write_page(page_idx, chunk):
                    written += 1
                else:
                    failed += 1

            verified = False
            if failed == 0 and self.cfg.nfc.verify_writes:
                verify_ok = True
                for i in range(0, pages_needed, 4):
                    rb = self.driver.read_block(4 + i)
                    if rb is None:
                        verify_ok = False
                        break
                    for off in range(4):
                        if i + off < pages_needed:
                            expected = tlv[(i + off) * 4 : (i + off + 1) * 4]
                            if rb[off * 4 : (off + 1) * 4] != expected:
                                verify_ok = False
                                break
                verified = verify_ok

            self.driver.halt()
            ok = failed == 0 and (verified or not self.cfg.nfc.verify_writes)
            return OperationResult(
                ok=ok,
                message=f"Wrote {desc} ({written} pages)" + (" [verified]" if verified else ""),
                written=written,
                failed=failed,
                verified=verified,
                tag_info=TagInfo(
                    uid=format_hex_colon(uid),
                    atqa=format_hex_colon(atqa),
                    sak=f"{sak:02X}",
                    tag_type=tag_type,
                    memory_family=family,
                    uid_size=len(uid),
                    capacity_bytes=cap,
                    total_units=units,
                    unit_name=unit_name,
                ),
            )

    # ------------------------------------------------------------------
    # Raw Block / Page Write
    # ------------------------------------------------------------------
    def write_raw(
        self,
        address: int,
        hex_data: str,
        key_hex: str = "FFFFFFFFFFFF",
        allow_trailer: bool = False,
    ) -> OperationResult:
        """Write raw hex to a single MIFARE Classic block (16B) or NTAG page (4B)."""
        clean_hex = hex_data.replace(":", "").replace(" ", "").strip()
        try:
            payload = bytes.fromhex(clean_hex)
        except ValueError:
            return OperationResult(ok=False, message="Invalid hex data.")

        with self._lock:
            res = self._poll_reliable(attempts=6)
            if res is None:
                return OperationResult(ok=False, message="No tag detected on the coil.")
            uid, atqa, sak = res
            tag_type, family, _, _, _ = identify_tag_type(uid, atqa, sak)

            if family == "ntag_ultralight":
                if len(payload) != 4:
                    self.driver.halt()
                    return OperationResult(ok=False, message="NTAG/Ultralight page write requires exactly 4 bytes (8 hex chars).")
                if address < 4:
                    self.driver.halt()
                    return OperationResult(ok=False, message="Refusing to write protected NTAG pages 0-3 (UID/Lock/CC).")
                ok = self.driver.write_page(address, payload)
                verified = False
                if ok and self.cfg.nfc.verify_writes:
                    rb = self.driver.read_block(address)
                    verified = rb is not None and rb[:4] == payload
                self.driver.halt()
                return OperationResult(
                    ok=ok,
                    message=f"Page {address} written" + (" [verified]" if verified else "") if ok else f"Failed writing page {address}",
                    written=1 if ok else 0,
                    failed=0 if ok else 1,
                    verified=verified,
                )

            if family == "mifare_classic":
                if len(payload) != 16:
                    self.driver.halt()
                    return OperationResult(ok=False, message="MIFARE Classic block write requires exactly 16 bytes (32 hex chars).")
                if address == 0:
                    self.driver.halt()
                    return OperationResult(ok=False, message="Use Clone -> Full+UID (Magic) to write Block 0 safely.")
                if address % 4 == 3 and self.cfg.nfc.protect_sector_trailers and not allow_trailer:
                    self.driver.halt()
                    return OperationResult(ok=False, message=f"Block {address} is a sector trailer (protected). Pass allow_trailer=True to override.")
                try:
                    key = bytes.fromhex(key_hex.replace(":", "").replace(" ", ""))
                except ValueError:
                    key = bytes.fromhex("FFFFFFFFFFFF")
                if not self.driver.authenticate("A", address, key, uid):
                    self.driver.stop_crypto1()
                    self.driver.halt()
                    return OperationResult(ok=False, message=f"Authentication failed on block {address} with Key A.")
                ok = self.driver.write_block(address, payload)
                verified = False
                if ok and self.cfg.nfc.verify_writes:
                    rb = self.driver.read_block(address)
                    verified = rb == payload
                self.driver.stop_crypto1()
                self.driver.halt()
                return OperationResult(
                    ok=ok,
                    message=f"Block {address} written" + (" [verified]" if verified else "") if ok else f"Failed writing block {address}",
                    written=1 if ok else 0,
                    failed=0 if ok else 1,
                    verified=verified,
                )

            self.driver.halt()
            return OperationResult(ok=False, message=f"Unsupported tag family for raw write: {tag_type}")

    # ------------------------------------------------------------------
    # Tag Cloner (NTAG/Ultralight + MIFARE Classic + Magic Gen1A/Gen2 UID)
    # ------------------------------------------------------------------
    def clone_dump(
        self,
        source: TagDump,
        write_uid: bool = False,
        magic_mode: str = "auto",  # auto | gen2 | gen1a
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> OperationResult:
        """Clone a saved/scanned TagDump onto a target tag on the coil."""
        with self._lock:
            res = self._poll_reliable(attempts=8)
            if res is None:
                return OperationResult(ok=False, message="No target tag detected. Place blank/target tag on coil.")
            uid, atqa, sak = res
            target_type, target_family, _, target_units, _ = identify_tag_type(uid, atqa, sak)

            if source.info.memory_family != target_family:
                self.driver.halt()
                return OperationResult(
                    ok=False,
                    message=f"Mismatch: {source.info.tag_type} != {target_type}",
                )

            if target_family == "ntag_ultralight":
                return self._clone_ntag(source, target_type, target_units, progress_cb)
            if target_family == "mifare_classic":
                return self._clone_mifare(source, uid, write_uid=write_uid, magic_mode=magic_mode, progress_cb=progress_cb)

            self.driver.halt()
            return OperationResult(ok=False, message=f"Cloning not supported for {target_type}.")

    def _clone_ntag(
        self,
        source: TagDump,
        target_type: str,
        target_units: int,
        progress_cb: Optional[Callable[[str], None]],
    ) -> OperationResult:
        p0_3 = self.driver.read_block(0)
        if p0_3 and len(p0_3) == 16 and p0_3[12] == 0xE1 and p0_3[14] in NTAG_CC_MAP:
            target_type, _, target_units = NTAG_CC_MAP[p0_3[14]]

        max_user_page = max(4, target_units - 5)
        written = 0
        skipped = 0
        failed = 0
        details: List[str] = []

        for page_idx in range(4, max_user_page):
            hex_val = source.memory.get(str(page_idx))
            if not hex_val or len(hex_val) != 8:
                skipped += 1
                continue
            if progress_cb and page_idx % 8 == 0:
                progress_cb(f"Cloning page {page_idx}/{max_user_page}...")
            data = bytes.fromhex(hex_val)
            if self.driver.write_page(page_idx, data):
                written += 1
            else:
                failed += 1
                details.append(f"Page {page_idx} write failed")

        verified = False
        if failed == 0 and written > 0 and self.cfg.nfc.verify_writes:
            verified = True
            for page_idx in range(4, max_user_page, 4):
                rb = self.driver.read_block(page_idx)
                if rb is None:
                    verified = False
                    break
                for off in range(4):
                    p = page_idx + off
                    hex_val = source.memory.get(str(p))
                    if p < max_user_page and hex_val and len(hex_val) == 8:
                        if rb[off * 4 : (off + 1) * 4] != bytes.fromhex(hex_val):
                            verified = False
                            details.append(f"Verify mismatch at page {p}")
                            break

        self.driver.halt()
        ok = failed == 0 and written > 0 and (verified or not self.cfg.nfc.verify_writes)
        return OperationResult(
            ok=ok,
            message=f"Cloned {written} NTAG pages onto {target_type}" + (" [verified]" if verified else ""),
            written=written,
            skipped=skipped,
            failed=failed,
            verified=verified,
            details=details,
        )

    def _clone_mifare(
        self,
        source: TagDump,
        target_uid: bytes,
        write_uid: bool,
        magic_mode: str,
        progress_cb: Optional[Callable[[str], None]],
    ) -> OperationResult:
        keys = self._parsed_keys()
        written = 0
        skipped = 0
        failed = 0
        details: List[str] = []

        # 1. Clone Data Blocks (Sectors 0..15, skipping Block 0 and Sector Trailers)
        for blk_idx in sorted(int(k) for k in source.memory.keys()):
            hex_val = source.memory[str(blk_idx)]
            if len(hex_val) != 32:
                skipped += 1
                continue
            if blk_idx == 0:
                continue  # Handled separately below if write_uid=True
            if blk_idx % 4 == 3:
                skipped += 1  # Keep target sector trailers safe
                continue

            if progress_cb and blk_idx % 4 == 0:
                progress_cb(f"Cloning MIFARE block {blk_idx}...")

            authed = False
            for key in keys:
                if self.driver.authenticate("A", blk_idx, key, target_uid):
                    authed = True
                    break
                self.driver.stop_crypto1()
                re_res = self.driver.poll_tag(wake_all=True)
                if re_res is None:
                    break

            if not authed:
                failed += 1
                details.append(f"Auth failed on block {blk_idx}")
                continue

            payload = bytes.fromhex(hex_val)
            if self.driver.write_block(blk_idx, payload):
                written += 1
            else:
                failed += 1
                details.append(f"Write failed on block {blk_idx}")

        self.driver.stop_crypto1()

        # 2. Optional Block 0 (UID) cloning for Magic Gen2 (CUID) or Gen1A cards
        uid_cloned = False
        if write_uid:
            blk0_hex = source.memory.get("0")
            if blk0_hex and len(blk0_hex) == 32:
                blk0 = bytearray(bytes.fromhex(blk0_hex))
                # Ensure BCC byte (index 4) is always valid so we never brick a CUID card!
                blk0[4] = compute_bcc(bytes(blk0[:4]))
                if progress_cb:
                    progress_cb("Writing Block 0 (UID)...")

                # Try Gen2 CUID (normal auth on block 0 + write_block(0))
                if magic_mode in ("auto", "gen2"):
                    re_res = self._poll_reliable(attempts=3)
                    if re_res is not None:
                        cur_uid = re_res[0]
                        for key in keys:
                            if self.driver.authenticate("A", 0, key, cur_uid):
                                if self.driver.write_block(0, bytes(blk0)):
                                    uid_cloned = True
                                    written += 1
                                    details.append(f"UID cloned via Gen2 CUID -> {format_hex_colon(bytes(blk0[:4]))}")
                                break
                        self.driver.stop_crypto1()

                # Try Gen1A Chinese Magic backdoor if Gen2 didn't succeed
                if not uid_cloned and magic_mode in ("auto", "gen1a"):
                    if self.driver.magic_gen1a_unlock():
                        if self.driver.write_block(0, bytes(blk0)):
                            uid_cloned = True
                            written += 1
                            details.append(f"UID cloned via Gen1A Magic -> {format_hex_colon(bytes(blk0[:4]))}")

                if not uid_cloned:
                    failed += 1
                    details.append("Block 0 UID write rejected (target is not a writable Magic Gen1A/Gen2 card).")
            else:
                failed += 1
                details.append("Source dump has no Block 0 data for UID cloning.")

        self.driver.halt()
        ok = failed == 0 and written > 0
        msg = f"Cloned {written} MIFARE blocks"
        if write_uid:
            msg += " + UID" if uid_cloned else " (UID write failed)"
        return OperationResult(
            ok=ok,
            message=msg,
            written=written,
            skipped=skipped,
            failed=failed,
            verified=ok,
            details=details,
        )
