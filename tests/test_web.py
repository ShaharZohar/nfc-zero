"""Unit tests for the companion Flask Web UI REST API."""

import tempfile
import unittest

from nfc_zero.config import AppConfig
from nfc_zero.hardware import MockRC522Driver
from nfc_zero.nfc import NfcService
from nfc_zero.storage import TagStore
from nfc_zero.ui.web import create_web_app


class TestWebUI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = AppConfig()
        self.cfg.hardware.mode = "mock"
        self.driver = MockRC522Driver()
        self.driver.open()
        self.svc = NfcService(self.cfg, driver=self.driver)
        self.store = TagStore(self.tmp.name)
        self.app = create_web_app(self.svc, self.store)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_index_and_status(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"NFC-ZERO", r.data)

        st = self.client.get("/api/status").get_json()
        self.assertTrue(st["diagnostics"]["ok"])
        self.assertEqual(st["diagnostics"]["backend"], "mock")
        self.assertEqual(len(st["virtual_tags"]), 3)

    def test_scan_save_export_and_clone_api(self):
        # Select MIFARE 1K and scan
        self.client.post("/api/mock/select", json={"index": 1})
        scan = self.client.post("/api/scan").get_json()
        self.assertTrue(scan["ok"])
        self.assertEqual(scan["dump"]["info"]["uid"], "DE:AD:BE:EF")

        # Save to vault
        saved = self.client.post("/api/tags/save", json={"label": "Office Fob"}).get_json()
        self.assertTrue(saved["ok"])
        fname = saved["filename"]

        # Export .nfc
        exp = self.client.get(f"/api/tags/{fname}/export.nfc")
        self.assertEqual(exp.status_code, 200)
        self.assertIn(b"Filetype: Flipper NFC device", exp.data)

        # Switch to blank Magic CUID card and clone with UID
        self.client.post("/api/mock/select", json={"index": 2})
        cl = self.client.post("/api/clone", json={"filename": fname, "write_uid": True}).get_json()
        self.assertTrue(cl["ok"])
        self.assertEqual(self.driver.active_tag.uid.hex().upper(), "DEADBEEF")


if __name__ == "__main__":
    unittest.main()
