"""CLI entrypoint for NFC-ZERO (Cardputer Zero + RFID-RC522)."""

from __future__ import annotations

import argparse
import signal
import sys
import time
from typing import Optional

from .config import load_config
from .nfc import NfcService
from .storage import TagStore


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="nfc-zero",
        description="RFID-RC522 NFC Reader, Writer & Cloner for M5Stack Cardputer Zero",
    )
    parser.add_argument("-c", "--config", default="config.yaml", help="Path to config.yaml")
    parser.add_argument("--demo", action="store_true", help="Force Mock/Demo simulator mode (no hardware required)")
    parser.add_argument("--rc522", action="store_true", help="Force real RC522 SPI hardware mode")
    parser.add_argument("--web", action="store_true", help="Enable companion Flask Web UI")
    parser.add_argument("--port", type=int, help="Override Web UI port (default 8080)")
    parser.add_argument("--no-tui", action="store_true", help="Run headless (with Web UI)")
    parser.add_argument("--diag", action="store_true", help="Run RC522 hardware diagnostics and exit")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    cfg = load_config(args.config)

    if args.demo:
        cfg.hardware.mode = "mock"
    elif args.rc522:
        cfg.hardware.mode = "rc522"
    if args.web:
        cfg.ui.web_enabled = True
    if args.port:
        cfg.ui.web_port = args.port
    if args.no_tui:
        cfg.ui.tui_enabled = False

    service = NfcService(cfg)
    store = TagStore(cfg.storage.tags_dir)

    if args.diag:
        d = service.diagnostics()
        print(f"Backend:   {d.backend}")
        print(f"Status:    {'OK' if d.ok else 'FAIL'}")
        print(f"Chip:      {d.chip_name} ({hex(d.version_byte) if d.version_byte is not None else 'N/A'})")
        print(f"SPI:       {d.spi_path} @ {d.spi_speed_hz} Hz")
        print(f"RST Pin:   GPIO{d.rst_pin} ({d.rst_backend})")
        if d.error:
            print(f"Error:     {d.error}")
        for h in d.hints:
            print(f"Hint:      {h}")
        service.close()
        return 0 if d.ok else 1

    from .ui import DashboardUI, get_local_ip, start_web_viewer

    def _start_web() -> None:
        start_web_viewer(service, store, host=cfg.ui.web_host, port=cfg.ui.web_port)

    if cfg.ui.web_enabled:
        _start_web()

    try:
        if cfg.ui.tui_enabled:
            ui = DashboardUI(cfg, args.config, service=service, store=store, start_web_fn=_start_web)
            return ui.run()

        # Headless mode (e.g. systemd service with --no-tui --web)
        stop = False

        def _stop(_sig, _frame) -> None:
            nonlocal stop
            stop = True

        signal.signal(signal.SIGINT, _stop)
        signal.signal(signal.SIGTERM, _stop)
        if cfg.ui.web_enabled:
            print(f"NFC-ZERO headless Web UI listening on http://{get_local_ip()}:{cfg.ui.web_port}")
        while not stop:
            time.sleep(0.25)
        return 0
    finally:
        service.close()


if __name__ == "__main__":
    sys.exit(main())
