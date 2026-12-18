"""Unit tests for NfcService read, write, safety guards, and cloning."""

import unittest

from nfc_zero.config import AppConfig
from nfc_zero.hardware import MockRC522Driver, compute_bcc
from nfc_zero.nfc import NfcService


class TestNfcService(unittest.TestCase):
    def setUp(self):
        self.cfg = AppConfig()
        self.cfg.hardware.mode = "mock"
        self.driver = MockRC522Driver()
        self.driver.open()
        self.svc = NfcService(self.cfg, driver=self.driver)

    def test_bcc_calculation(self):
        self.assertEqual(compute_bcc(bytes.fromhex("DEADBEEF")), 0xDE ^ 0xAD ^ 0xBE ^ 0xEF)

    def test_read_and_write_ntag215(self):
        # Virtual tag 0 is NTAG215
        self.driver.select_virtual_tag(0)
        dump = self.svc.read_full_dump()
        self.assertIsNotNone(dump)
        self.assertEqual(dump.info.tag_type, "NTAG215")
        self.assertEqual(dump.info.uid_size, 7)
        self.assertEqual(len(dump.ndef_records), 1)
        self.assertEqual(dump.ndef_records[0].value, "https://docs.m5stack.com")

        # Write new NDEF Text and verify
        res = self.svc.write_ndef_text("Cardputer Zero NFC")
        self.assertTrue(res.ok)
        self.assertTrue(res.verified)

        dump2 = self.svc.read_full_dump()
        self.assertEqual(dump2.ndef_records[0].record_type, "text")
        self.assertEqual(dump2.ndef_records[0].value, "Cardputer Zero NFC")

    def test_mifare_read_and_sector_trailer_guard(self):
        # Virtual tag 1 is MIFARE Classic 1K
        self.driver.select_virtual_tag(1)
        dump = self.svc.read_full_dump()
        self.assertIsNotNone(dump)
        self.assertEqual(dump.info.tag_type, "MIFARE Classic 1K")
        self.assertEqual(dump.info.uid, "DE:AD:BE:EF")
        self.assertEqual(len(dump.memory), 64)
        self.assertIn("4", dump.memory)

        # Sector trailer (block 7) should be protected by default
        blocked = self.svc.write_raw(7, "00" * 16)
        self.assertFalse(blocked.ok)
        self.assertIn("protected", blocked.message.lower())

        # Data block (block 6) should write cleanly
        ok_res = self.svc.write_raw(6, "A1B2C3D4" * 4)
        self.assertTrue(ok_res.ok)
        self.assertTrue(ok_res.verified)

    def test_mifare_clone_with_magic_uid(self):
        # Read source MIFARE Classic 1K (UID DE:AD:BE:EF)
        self.driver.select_virtual_tag(1)
        source_dump = self.svc.read_full_dump()
        self.assertIsNotNone(source_dump)

        # Switch coil to Blank Magic CUID Gen2 card (UID 11:22:33:44)
        self.driver.select_virtual_tag(2)
        self.assertEqual(self.driver.active_tag.uid.hex().upper(), "11223344")

        # Clone data + UID
        res = self.svc.clone_dump(source_dump, write_uid=True, magic_mode="auto")
        self.assertTrue(res.ok, res.details)
        self.assertEqual(self.driver.active_tag.uid.hex().upper(), "DEADBEEF")

        # Verify block 4 user payload was cloned
        cloned_dump = self.svc.read_full_dump()
        self.assertEqual(cloned_dump.info.uid, "DE:AD:BE:EF")
        self.assertEqual(cloned_dump.memory["4"], source_dump.memory["4"])
        self.assertEqual(cloned_dump.memory["5"], source_dump.memory["5"])


if __name__ == "__main__":
    unittest.main()
