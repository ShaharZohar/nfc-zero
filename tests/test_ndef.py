"""Unit tests for pure-Python NDEF Text/URI codec and Type 2 TLV framing."""

import unittest

from nfc_zero.nfc.ndef import (
    encode_ndef_text,
    encode_ndef_uri,
    extract_ndef_from_type2,
    wrap_type2_tlv,
)


class TestNdef(unittest.TestCase):
    def test_text_roundtrip(self):
        msg = encode_ndef_text("Hello Cardputer Zero!", lang="en")
        tlv = wrap_type2_tlv(msg)
        self.assertEqual(len(tlv) % 4, 0)
        recs = extract_ndef_from_type2(tlv)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].record_type, "text")
        self.assertEqual(recs[0].lang, "en")
        self.assertEqual(recs[0].value, "Hello Cardputer Zero!")

    def test_uri_https_compression_roundtrip(self):
        url = "https://docs.m5stack.com/en/CardputerZero"
        msg = encode_ndef_uri(url)
        tlv = wrap_type2_tlv(msg)
        recs = extract_ndef_from_type2(tlv)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].record_type, "uri")
        self.assertEqual(recs[0].value, url)

    def test_uri_mailto_roundtrip(self):
        url = "mailto:test@example.com"
        recs = extract_ndef_from_type2(wrap_type2_tlv(encode_ndef_uri(url)))
        self.assertEqual(recs[0].value, url)


if __name__ == "__main__":
    unittest.main()
