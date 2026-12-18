"""Unit tests for TagStore JSON persistence and Flipper Zero .nfc interop."""

import tempfile
import unittest

from nfc_zero.config import AppConfig
from nfc_zero.hardware import MockRC522Driver
from nfc_zero.nfc import NfcService
from nfc_zero.storage import TagStore


class TestTagStore(unittest.TestCase):
    def test_save_list_load_delete_and_flipper_roundtrip(self):
        cfg = AppConfig()
        cfg.hardware.mode = "mock"
        drv = MockRC522Driver()
        drv.open()
        svc = NfcService(cfg, driver=drv)

        drv.select_virtual_tag(0)  # NTAG215
        dump = svc.read_full_dump()
        self.assertIsNotNone(dump)

        with tempfile.TemporaryDirectory() as tmp:
            store = TagStore(tmp)
            path = store.save(dump, label="My Smart Poster")
            self.assertTrue(path.exists())

            tags = store.list_tags()
            self.assertEqual(len(tags), 1)
            self.assertEqual(tags[0].label, "My Smart Poster")

            # Export to Flipper .nfc and re-import
            nfc_text = store.export_flipper_nfc(tags[0])
            self.assertIn("Filetype: Flipper NFC device", nfc_text)
            self.assertIn("Page 4:", nfc_text)

            imported = store.import_flipper_nfc(nfc_text, label="Re-imported")
            self.assertEqual(imported.info.uid, dump.info.uid)
            self.assertEqual(len(imported.ndef_records), 1)
            self.assertEqual(imported.ndef_records[0].value, "https://docs.m5stack.com")

            self.assertTrue(store.delete(path.name))
            self.assertEqual(len(store.list_tags()), 0)


if __name__ == "__main__":
    unittest.main()
