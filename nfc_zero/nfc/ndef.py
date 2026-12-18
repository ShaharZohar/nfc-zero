"""Pure-Python NDEF encoder & decoder (NFC Forum Type 2 TLV + Well-Known Text/URI)."""

from __future__ import annotations

from typing import List

from .models import NdefRecordView

# NFC Forum URI Record Type Definition prefix table
URI_PREFIXES: List[str] = [
    "",
    "http://www.",
    "https://www.",
    "http://",
    "https://",
    "tel:",
    "mailto:",
    "ftp://anonymous:anonymous@",
    "ftp://ftp.",
    "ftps://",
    "sftp://",
    "smb://",
    "nfs://",
    "ftp://",
    "dav://",
    "news:",
    "telnet://",
    "imap:",
    "rtsp://",
    "urn:",
    "pop:",
    "sip:",
    "sips:",
    "tftp:",
    "btspp://",
    "btl2cap://",
    "btgoep://",
    "tcpobex://",
    "irdaobex://",
    "file://",
    "urn:epc:id:",
    "urn:epc:tag:",
    "urn:epc:pat:",
    "urn:epc:raw:",
    "urn:epc:",
    "urn:nfc:",
]


def encode_ndef_text(text: str, lang: str = "en") -> bytes:
    """Encode a single Well-Known Text ('T') NDEF record (not yet TLV-wrapped)."""
    lang_bytes = lang.encode("ascii", errors="ignore")[:63]
    text_bytes = text.encode("utf-8")
    payload = bytes([len(lang_bytes)]) + lang_bytes + text_bytes
    return _build_single_record(tnf=0x01, rec_type=b"T", payload=payload)


def encode_ndef_uri(uri: str) -> bytes:
    """Encode a single Well-Known URI ('U') NDEF record using standard prefix compression."""
    prefix_code = 0x00
    remainder = uri
    # Pick longest matching prefix
    best_len = 0
    for code, prefix in enumerate(URI_PREFIXES):
        if prefix and uri.startswith(prefix) and len(prefix) > best_len:
            prefix_code = code
            remainder = uri[len(prefix) :]
            best_len = len(prefix)
    payload = bytes([prefix_code]) + remainder.encode("utf-8")
    return _build_single_record(tnf=0x01, rec_type=b"U", payload=payload)


def _build_single_record(tnf: int, rec_type: bytes, payload: bytes) -> bytes:
    mb = 0x80
    me = 0x40
    if len(payload) < 256:
        sr = 0x10
        header = bytes([mb | me | sr | (tnf & 0x07), len(rec_type), len(payload)])
    else:
        header = bytes([mb | me | (tnf & 0x07), len(rec_type)]) + len(payload).to_bytes(4, "big")
    return header + rec_type + payload


def wrap_type2_tlv(ndef_message: bytes) -> bytes:
    """Wrap an NDEF message in Type 2 TLV (0x03 <len> <msg> 0xFE) padded to 4-byte pages."""
    length = len(ndef_message)
    if length < 0xFF:
        tlv = bytes([0x03, length]) + ndef_message + b"\xFE"
    else:
        tlv = bytes([0x03, 0xFF]) + length.to_bytes(2, "big") + ndef_message + b"\xFE"
    pad = (-len(tlv)) % 4
    return tlv + (b"\x00" * pad)


def extract_ndef_from_type2(user_bytes: bytes) -> List[NdefRecordView]:
    """Parse TLV blocks from NTAG/Ultralight user memory (starting at page 4)."""
    idx = 0
    n = len(user_bytes)
    while idx < n:
        tag = user_bytes[idx]
        idx += 1
        if tag == 0x00:  # NULL TLV
            continue
        if tag == 0xFE:  # Terminator TLV
            break
        if idx >= n:
            break
        length = user_bytes[idx]
        idx += 1
        if length == 0xFF:
            if idx + 2 > n:
                break
            length = int.from_bytes(user_bytes[idx : idx + 2], "big")
            idx += 2
        if idx + length > n:
            break
        value = user_bytes[idx : idx + length]
        idx += length
        if tag == 0x03:  # NDEF Message TLV
            return parse_ndef_message(value)
    return []


def parse_ndef_message(msg: bytes) -> List[NdefRecordView]:
    """Decode one or more NDEF records from raw NDEF message bytes."""
    records: List[NdefRecordView] = []
    idx = 0
    n = len(msg)
    while idx < n:
        flags = msg[idx]
        idx += 1
        tnf = flags & 0x07
        me = bool(flags & 0x40)
        sr = bool(flags & 0x10)
        il = bool(flags & 0x08)

        if idx >= n:
            break
        type_len = msg[idx]
        idx += 1

        if sr:
            if idx >= n:
                break
            payload_len = msg[idx]
            idx += 1
        else:
            if idx + 4 > n:
                break
            payload_len = int.from_bytes(msg[idx : idx + 4], "big")
            idx += 4

        id_len = 0
        if il:
            if idx >= n:
                break
            id_len = msg[idx]
            idx += 1

        if idx + type_len + id_len + payload_len > n:
            break

        rec_type = msg[idx : idx + type_len]
        idx += type_len + id_len
        payload = msg[idx : idx + payload_len]
        idx += payload_len

        records.append(_decode_record(tnf, rec_type, payload))
        if me:
            break
    return records


def _decode_record(tnf: int, rec_type: bytes, payload: bytes) -> NdefRecordView:
    type_str = rec_type.decode("ascii", errors="replace")
    if tnf == 0x01 and rec_type == b"T" and payload:
        status = payload[0]
        is_utf16 = bool(status & 0x80)
        lang_len = status & 0x3F
        lang = payload[1 : 1 + lang_len].decode("ascii", errors="replace")
        text_bytes = payload[1 + lang_len :]
        text = text_bytes.decode("utf-16" if is_utf16 else "utf-8", errors="replace")
        return NdefRecordView(record_type="text", value=text, lang=lang, tnf=tnf, raw_type="T")

    if tnf == 0x01 and rec_type == b"U" and payload:
        code = payload[0]
        prefix = URI_PREFIXES[code] if code < len(URI_PREFIXES) else ""
        uri = prefix + payload[1:].decode("utf-8", errors="replace")
        return NdefRecordView(record_type="uri", value=uri, tnf=tnf, raw_type="U")

    printable = payload.decode("utf-8", errors="replace")
    if not printable or any(ord(c) < 32 and c not in "\r\n\t" for c in printable):
        printable = payload.hex().upper()
    return NdefRecordView(record_type="raw", value=printable, tnf=tnf, raw_type=type_str or f"TNF{tnf}")
