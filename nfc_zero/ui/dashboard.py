"""Interactive 320x170-friendly Rich TUI Dashboard for NFC-ZERO."""

from __future__ import annotations

import os
import select
import socket
import sys
import time
from pathlib import Path
from typing import Any, Callable, List, Optional

from rich.console import Console
from rich.panel import Panel

from .. import __version__
from ..config import AppConfig, save_config
from ..hardware import MockRC522Driver
from ..nfc import NfcService, TagDump
from ..storage import TagStore


def get_local_ip() -> str:
    """Return primary LAN IPv4 address without external traffic."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.2)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _read_key(timeout: float = 0.2) -> str:
    """Read a single keypress using unbuffered os.read so arrow keys work cleanly."""
    if not sys.stdin.isatty():
        time.sleep(timeout)
        return ""
    fd = sys.stdin.fileno()
    rlist, _, _ = select.select([fd], [], [], timeout)
    if not rlist:
        return ""
    data = os.read(fd, 16)
    if not data:
        return ""

    if data.startswith((b"\x1b[A", b"\x1bOA")):
        return "UP"
    if data.startswith((b"\x1b[B", b"\x1bOB")):
        return "DOWN"
    if data.startswith((b"\x1b[C", b"\x1bOC")):
        return "RIGHT"
    if data.startswith((b"\x1b[D", b"\x1bOD")):
        return "LEFT"
    if data == b"\x1b":
        return "ESC"

    ch = data.decode("utf-8", errors="ignore")[:1]
    if ch in ("\r", "\n"):
        return "ENTER"
    if ch in ("\x7f", "\x08"):
        return "BACK"
    return ch


class DashboardUI:
    """Compact 320x170 TUI: Read, Write, Clone, Saved Tags, Hardware Check, Settings."""

    MENU_ITEMS = [
        ("1", "Read Tag"),
        ("2", "Write Tag"),
        ("3", "Clone Tag"),
        ("4", "Saved Tags"),
        ("5", "Hardware Check"),
        ("6", "Settings"),
    ]

    def __init__(
        self,
        cfg: AppConfig,
        config_path: str | Path,
        service: NfcService,
        store: TagStore,
        start_web_fn: Optional[Callable[[], None]] = None,
    ) -> None:
        self.cfg = cfg
        self.config_path = Path(config_path)
        self.service = service
        self.store = store
        self.start_web_fn = start_web_fn
        self.console = Console()
        self.selected = 0
        self.status_msg = "Ready"
        self._web_started = cfg.ui.web_enabled
        self._old_termios = None

    def _draw(self, renderable: Any, clear_first: bool = False) -> None:
        if clear_first:
            self.console.clear()
        else:
            sys.stdout.write("\x1b[H")
            sys.stdout.flush()
        self.console.print(renderable)

    def _set_cbreak(self) -> None:
        if sys.stdin.isatty():
            import termios
            import tty

            fd = sys.stdin.fileno()
            if self._old_termios is None:
                self._old_termios = termios.tcgetattr(fd)
            tty.setcbreak(fd)

    def _restore_term(self) -> None:
        if sys.stdin.isatty() and self._old_termios is not None:
            import termios

            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._old_termios)

    def _prompt_line(self, title: str, prompt: str, default: str = "") -> Optional[str]:
        """Temporarily switch to cooked input for typing text/URL/hex on Cardputer keyboard."""
        self._restore_term()
        self.console.clear()
        self.console.print(
            Panel(
                f"[bold cyan]{prompt}[/]\n[dim]Leave empty & press Enter to cancel[/]",
                title=f"[bold white]{title}[/]",
                border_style="cyan",
                padding=(0, 1),
            )
        )
        try:
            suffix = f" [{default}]" if default else ""
            val = input(f"> {suffix} ").strip()
            result = val if val else (default if default else None)
        except (EOFError, KeyboardInterrupt):
            result = None
        finally:
            self._set_cbreak()
        return result

    def _hw_badge(self) -> str:
        diag = self.service.diagnostics()
        if diag.backend == "mock":
            return "[bold yellow]DEMO[/]"
        if diag.ok and diag.version_byte is not None:
            return f"[bold green]RC522 0x{diag.version_byte:02X}[/]"
        return "[bold red]NO RC522[/]"

    def _render_main(self) -> Panel:
        if self.cfg.ui.web_enabled:
            web_str = f"[bold green]WEB:[/] [cyan]{get_local_ip()}:{self.cfg.ui.web_port}[/]"
        else:
            web_str = "[dim]WEB: OFF[/]"
        lines: List[str] = [f"{web_str} | {self._hw_badge()}"]
        for idx, (num, label) in enumerate(self.MENU_ITEMS):
            if idx == self.selected:
                lines.append(f"[black on cyan] > {num}. {label:<16} [/]")
            else:
                lines.append(f"   [bold white]{num}. {label}[/]")
        lines.append(f"[dim]{self.status_msg[:38]} | 1-6 q:Quit[/]")
        return Panel(
            "\n".join(lines),
            title=f"[bold white]NFC-ZERO v{__version__}[/]",
            border_style="bright_blue",
            padding=(0, 1),
        )

    def run(self) -> int:
        self._set_cbreak()
        try:
            self._draw(self._render_main(), clear_first=True)
            while True:
                key = _read_key(timeout=0.25)
                if not key:
                    continue
                if key in ("q", "Q"):
                    break
                if key == "UP":
                    self.selected = (self.selected - 1) % len(self.MENU_ITEMS)
                elif key == "DOWN":
                    self.selected = (self.selected + 1) % len(self.MENU_ITEMS)
                elif key in ("1", "2", "3", "4", "5", "6"):
                    self.selected = int(key) - 1
                    self._dispatch_menu(self.selected)
                    self._draw(self._render_main(), clear_first=True)
                    continue
                elif key == "ENTER":
                    self._dispatch_menu(self.selected)
                    self._draw(self._render_main(), clear_first=True)
                    continue
                self._draw(self._render_main(), clear_first=False)
        finally:
            self._restore_term()
            self.console.clear()
        return 0

    def _dispatch_menu(self, idx: int) -> None:
        if idx == 0:
            self._screen_read()
        elif idx == 1:
            self._screen_write()
        elif idx == 2:
            self._screen_clone()
        elif idx == 3:
            self._screen_vault()
        elif idx == 4:
            self._screen_hardware()
        elif idx == 5:
            self._screen_settings()

    # ------------------------------------------------------------------
    # 1. Read Tag Screen
    # ------------------------------------------------------------------
    def _screen_read(self) -> None:
        last_dump: Optional[TagDump] = self.service.last_dump
        note = "Hold tag on RC522 coil..."
        is_mock = isinstance(self.service.driver, MockRC522Driver)
        last_poll = 0.0
        poll_sec = max(0.08, self.cfg.hardware.poll_interval_ms / 1000.0)

        def render(clear: bool = False) -> None:
            lines: List[str] = []
            if last_dump is None:
                lines.append("[bold yellow]Waiting for 13.56 MHz tag...[/]")
                lines.append(f"[dim]{note}[/]")
            else:
                info = last_dump.info
                lines.append(f"[bold green]UID:[/]  [bold white]{info.uid}[/]")
                lines.append(f"[bold cyan]Type:[/] {info.tag_type} ({info.capacity_bytes}B)")
                lines.append(f"[dim]ATQA:{info.atqa} SAK:{info.sak} {len(last_dump.memory)} {info.unit_name}s[/]")
                if last_dump.ndef_records:
                    rec = last_dump.ndef_records[0]
                    lines.append(f"[bold magenta]NDEF({rec.record_type}):[/] {rec.value[:26]}")
                elif last_dump.keys_found:
                    lines.append(f"[dim]Keys found: {len(last_dump.keys_found)} sectors[/]")
                lines.append(f"[cyan]{note[:38]}[/]")
            hint = "r:Dump s:Save h:Hex " + ("t:Tag " if is_mock else "") + "Esc:Back"
            lines.append(f"[dim]{hint}[/]")
            self._draw(
                Panel("\n".join(lines), title="[bold white]1. Read Tag[/]", border_style="green", padding=(0, 1)),
                clear_first=clear,
            )

        render(clear=True)
        while True:
            now = time.monotonic()
            if now - last_poll >= poll_sec:
                last_poll = now
                info = self.service.quick_scan()
                if info is not None and (last_dump is None or last_dump.info.uid != info.uid):
                    note = "Tag detected! Dumping..."
                    render(clear=False)
                    dump = self.service.read_full_dump()
                    if dump is not None:
                        last_dump = dump
                        note = f"Read {len(dump.memory)} {dump.info.unit_name}s OK"
                        render(clear=True)

            key = _read_key(timeout=0.12)
            if not key:
                continue
            if key in ("ESC", "q", "Q", "BACK"):
                return
            if key in ("r", "R", "ENTER"):
                note = "Scanning..."
                render(clear=False)
                dump = self.service.read_full_dump()
                if dump:
                    last_dump = dump
                    note = f"Dumped {len(dump.memory)} {dump.info.unit_name}s"
                else:
                    note = "No tag found on coil"
                render(clear=True)
            elif key in ("s", "S") and last_dump is not None:
                label = self._prompt_line("Save Tag", "Enter label for this tag:", default=last_dump.info.tag_type)
                if label is not None:
                    path = self.store.save(last_dump, label=label)
                    note = f"Saved: {path.name[:24]}"
                    self.status_msg = f"Saved {label}"
                render(clear=True)
            elif key in ("h", "H") and last_dump is not None:
                self._screen_hex_view(last_dump)
                render(clear=True)
            elif key in ("t", "T") and is_mock:
                drv = self.service.driver
                assert isinstance(drv, MockRC522Driver)
                tag = drv.select_virtual_tag(drv._active_idx + 1)
                last_dump = None
                note = f"Virtual tag -> {tag.name}"
                render(clear=True)

    def _screen_hex_view(self, dump: TagDump) -> None:
        items = sorted(((int(k), v) for k, v in dump.memory.items()), key=lambda x: x[0])
        offset = 0
        page_size = 6

        def render(clear: bool = False) -> None:
            lines = [f"[bold cyan]{dump.info.uid}[/] ({len(items)} {dump.info.unit_name}s)"]
            for idx, hex_val in items[offset : offset + page_size]:
                if len(hex_val) == 8:
                    spaced = " ".join(hex_val[i : i + 2] for i in range(0, 8, 2))
                    ascii_s = "".join(chr(b) if 32 <= b < 127 else "." for b in bytes.fromhex(hex_val))
                    lines.append(f"[dim]{idx:03d}:[/] {spaced} [cyan]{ascii_s}[/]")
                else:
                    lines.append(f"[dim]{idx:02d}:[/] {hex_val[:16]} {hex_val[16:32]}")
            lines.append("[dim]Up/Dn:Scroll Esc:Back[/]")
            self._draw(
                Panel("\n".join(lines), title="[bold white]Hex Memory View[/]", border_style="cyan", padding=(0, 1)),
                clear_first=clear,
            )

        render(clear=True)
        while True:
            key = _read_key(timeout=0.2)
            if not key:
                continue
            if key in ("ESC", "q", "Q", "BACK"):
                return
            if key == "DOWN" and offset + page_size < len(items):
                offset += 1
                render(clear=True)
            elif key == "UP" and offset > 0:
                offset -= 1
                render(clear=True)

    # ------------------------------------------------------------------
    # 2. Write Tag Screen
    # ------------------------------------------------------------------
    def _screen_write(self) -> None:
        opts = [
            ("1", "Write NDEF Text (NTAG)"),
            ("2", "Write NDEF URL  (NTAG)"),
            ("3", "Write Raw Hex Block/Page"),
        ]
        sel = 0
        msg = "Place writable tag on coil"

        def render(clear: bool = False) -> None:
            lines = []
            for idx, (n, lbl) in enumerate(opts):
                if idx == sel:
                    lines.append(f"[black on cyan] > {n}. {lbl:<24} [/]")
                else:
                    lines.append(f"   [bold white]{n}. {lbl}[/]")
            lines.append(f"[yellow]{msg[:72]}[/]")
            lines.append("[dim]1-3/Enter Esc:Back[/]")
            self._draw(
                Panel("\n".join(lines), title="[bold white]2. Write Tag[/]", border_style="yellow", padding=(0, 1)),
                clear_first=clear,
            )

        render(clear=True)
        while True:
            key = _read_key(timeout=0.2)
            if not key:
                continue
            if key in ("ESC", "q", "Q", "BACK"):
                return
            if key == "UP":
                sel = (sel - 1) % len(opts)
                render(clear=False)
            elif key == "DOWN":
                sel = (sel + 1) % len(opts)
                render(clear=False)
            elif key in ("1", "2", "3", "ENTER"):
                if key in ("1", "2", "3"):
                    sel = int(key) - 1
                if sel == 0:
                    text = self._prompt_line("Write NDEF Text", "Enter text to write to NTAG:")
                    if text:
                        res = self.service.write_ndef_text(text)
                        msg = res.message
                elif sel == 1:
                    url = self._prompt_line("Write NDEF URL", "Enter URL (e.g. https://...):", default="https://")
                    if url:
                        res = self.service.write_ndef_uri(url)
                        msg = res.message
                elif sel == 2:
                    addr_s = self._prompt_line("Raw Write", "Block/Page number (e.g. 4):")
                    if addr_s and addr_s.isdigit():
                        hex_s = self._prompt_line("Raw Write", "Hex (8 chars NTAG / 32 chars MIFARE):")
                        if hex_s:
                            res = self.service.write_raw(int(addr_s), hex_s)
                            msg = res.message
                self.status_msg = msg
                render(clear=True)

    # ------------------------------------------------------------------
    # 3. Clone Tag Screen
    # ------------------------------------------------------------------
    def _screen_clone(self, preselected: Optional[TagDump] = None) -> None:
        source: Optional[TagDump] = preselected or self.service.last_dump
        write_uid = False
        sel = 3 if source is not None else 0
        msg = "Pick source, then place target tag"
        is_mock = isinstance(self.service.driver, MockRC522Driver)

        def render(clear: bool = False) -> None:
            saved_count = len(self.store.list_tags())
            uid_label = "Mode: Full+UID (Magic)" if write_uid else "Mode: Data Only (Safe)"
            opts = [
                ("1", f"Choose from Saved ({saved_count})"),
                ("2", "Scan Source Tag"),
                ("3", uid_label),
                ("4", "Start Clone & Verify"),
            ]
            lines: List[str] = []
            if source is None:
                lines.append("[bold yellow]Src:[/] [dim](none selected)[/]")
            else:
                src_name = source.label[:14] if source.label else source.info.tag_type[:14]
                lines.append(f"[bold green]Src:[/] {src_name} [{source.info.uid[:14]}]")
            for idx, (n, lbl) in enumerate(opts):
                if idx == sel:
                    lines.append(f"[black on cyan] > {n}. {lbl:<24} [/]")
                else:
                    lines.append(f"   [bold white]{n}. {lbl}[/]")
            lines.append(f"[yellow]{msg[:72]}[/]")
            hint = "1-4/Enter " + ("t:Swap " if is_mock else "") + "Esc:Back"
            lines.append(f"[dim]{hint}[/]")
            self._draw(
                Panel("\n".join(lines), title="[bold white]3. Clone Tag[/]", border_style="magenta", padding=(0, 1)),
                clear_first=clear,
            )

        def wait_for_tag(title: str, prompt_text: str) -> Optional[Any]:
            """Continuously poll the RC522 coil until a tag is detected or Esc is pressed."""
            poll_sec = max(0.08, self.cfg.hardware.poll_interval_ms / 1000.0)
            last_poll = 0.0
            polls = 0
            spinner = "|/-\\"

            def draw_wait(clear: bool = False) -> None:
                ch = spinner[polls % len(spinner)]
                self._draw(
                    Panel(
                        f"[bold yellow]{prompt_text}[/]\n"
                        f"[cyan]Scanning {ch} (#{polls})[/] | {self._hw_badge()}\n"
                        f"[dim]Hold card flat on RC522 coil[/]\n"
                        f"[dim]Esc:Cancel[/]",
                        title=f"[bold white]{title}[/]",
                        border_style="magenta",
                        padding=(0, 1),
                    ),
                    clear_first=clear,
                )

            draw_wait(clear=True)
            while True:
                now = time.monotonic()
                if now - last_poll >= poll_sec:
                    last_poll = now
                    polls += 1
                    if polls % 5 == 0:
                        self.service.driver.reset_rf_field()
                    info = self.service.quick_scan()
                    if info is not None:
                        # Wake card cleanly from HALT so the next read/clone sees it immediately
                        self.service.driver.reset_rf_field()
                        return info
                    draw_wait(clear=False)
                k = _read_key(timeout=0.06)
                if k in ("ESC", "q", "Q", "BACK"):
                    return None

        def run_action(choice: int) -> None:
            nonlocal source, write_uid, msg, sel
            if choice == 0:
                if not self.store.list_tags():
                    msg = "No saved tags yet (save in 1.Read)"
                    render(clear=True)
                    return
                picked = self._pick_from_vault()
                if picked is not None:
                    source = picked
                    msg = f"Loaded: {picked.label[:24]}"
                    sel = 3
                render(clear=True)
            elif choice == 1:
                info = wait_for_tag("Scan Source Tag", "Place SOURCE tag on coil...")
                if info is None:
                    msg = "Source scan cancelled"
                    render(clear=True)
                    return
                msg = f"Reading {info.uid}..."
                render(clear=True)
                dump = self.service.read_full_dump()
                if dump:
                    source = dump
                    msg = f"Source loaded: {dump.info.uid}"
                    sel = 3
                else:
                    msg = "Read failed — hold card steady"
                render(clear=True)
            elif choice == 2:
                write_uid = not write_uid
                render(clear=True)
            elif choice == 3:
                if source is None:
                    msg = "Choose saved (1) or scan source (2)"
                    render(clear=True)
                    return
                target_info = wait_for_tag("Clone Target", "Place TARGET / BLANK tag on coil...")
                if target_info is None:
                    msg = "Clone cancelled"
                    render(clear=True)
                    return

                def on_prog(status: str) -> None:
                    self._draw(
                        Panel(
                            f"[bold green]Target:[/] {target_info.uid} ({target_info.tag_type})\n"
                            f"[bold cyan]{status}[/]\n[dim]Keep card steady on coil...[/]",
                            title="[bold white]Cloning...[/]",
                            border_style="magenta",
                            padding=(0, 1),
                        ),
                        clear_first=False,
                    )

                on_prog("Starting clone...")
                res = self.service.clone_dump(source, write_uid=write_uid, progress_cb=on_prog)
                msg = res.message if (res.ok or not res.details) else f"{res.message}: {res.details[0]}"
                self.status_msg = msg
                render(clear=True)

        render(clear=True)
        while True:
            key = _read_key(timeout=0.2)
            if not key:
                continue
            if key in ("ESC", "q", "Q", "BACK"):
                return
            if key == "UP":
                sel = (sel - 1) % 4
                render(clear=False)
            elif key == "DOWN":
                sel = (sel + 1) % 4
                render(clear=False)
            elif key in ("1", "2", "3", "4"):
                sel = int(key) - 1
                run_action(sel)
            elif key == "ENTER":
                run_action(sel)
            elif key in ("v", "V"):
                sel = 0
                run_action(0)
            elif key in ("s", "S"):
                sel = 1
                run_action(1)
            elif key in ("u", "U"):
                sel = 2
                run_action(2)
            elif key in ("c", "C"):
                sel = 3
                run_action(3)
            elif key in ("t", "T") and is_mock:
                drv = self.service.driver
                assert isinstance(drv, MockRC522Driver)
                tag = drv.select_virtual_tag(drv._active_idx + 1)
                msg = f"Target coil -> {tag.name}"
                render(clear=True)

    def _pick_from_vault(self) -> Optional[TagDump]:
        tags = self.store.list_tags()
        if not tags:
            return None
        sel = 0

        def render(clear: bool = False) -> None:
            lines: List[str] = []
            start = max(0, sel - 4)
            for idx, t in enumerate(tags[start : start + 5], start=start):
                lbl = f"{t.label[:18]} ({t.info.uid[:11]})"
                if idx == sel:
                    lines.append(f"[black on cyan] > {lbl:<32} [/]")
                else:
                    lines.append(f"   {lbl}")
            lines.append("[dim]Enter:Select Esc:Cancel[/]")
            self._draw(
                Panel("\n".join(lines), title="[bold white]Select Source Tag[/]", border_style="magenta", padding=(0, 1)),
                clear_first=clear,
            )

        render(clear=True)
        while True:
            key = _read_key(timeout=0.2)
            if not key:
                continue
            if key in ("ESC", "q", "Q", "BACK"):
                return None
            if key == "UP":
                sel = (sel - 1) % len(tags)
                render(clear=True)
            elif key == "DOWN":
                sel = (sel + 1) % len(tags)
                render(clear=True)
            elif key == "ENTER":
                return tags[sel]

    # ------------------------------------------------------------------
    # 4. Saved Tags Vault Screen
    # ------------------------------------------------------------------
    def _screen_vault(self) -> None:
        sel = 0
        msg = ""

        def render(tags: List[TagDump], clear: bool = False) -> None:
            lines: List[str] = []
            if not tags:
                lines.append("[dim]No saved tags yet.[/]")
                lines.append("[dim]Scan a tag in 1.Read & press 's'.[/]")
            else:
                start = max(0, sel - 3)
                for idx, t in enumerate(tags[start : start + 5], start=start):
                    row = f"{t.label[:16]} {t.info.uid[:14]}"
                    if idx == sel:
                        lines.append(f"[black on cyan] > {row:<32} [/]")
                    else:
                        lines.append(f"   {row}")
            if msg:
                lines.append(f"[yellow]{msg[:72]}[/]")
            lines.append("[dim]Enter:Hex c:Clone d:Del Esc:Back[/]")
            self._draw(
                Panel("\n".join(lines), title=f"[bold white]4. Saved Tags ({len(tags)})[/]", border_style="blue", padding=(0, 1)),
                clear_first=clear,
            )

        tags = self.store.list_tags()
        render(tags, clear=True)
        while True:
            key = _read_key(timeout=0.2)
            if not key:
                continue
            if key in ("ESC", "q", "Q", "BACK"):
                return
            if not tags:
                continue
            if key == "UP":
                sel = (sel - 1) % len(tags)
                render(tags, clear=True)
            elif key == "DOWN":
                sel = (sel + 1) % len(tags)
                render(tags, clear=True)
            elif key == "ENTER":
                self._screen_hex_view(tags[sel])
                render(tags, clear=True)
            elif key in ("c", "C"):
                self._screen_clone(preselected=tags[sel])
                tags = self.store.list_tags()
                sel = min(sel, max(0, len(tags) - 1))
                render(tags, clear=True)
            elif key in ("d", "D"):
                removed = tags[sel].filename
                self.store.delete(removed)
                msg = f"Deleted {removed[:24]}"
                tags = self.store.list_tags()
                sel = min(sel, max(0, len(tags) - 1))
                render(tags, clear=True)

    # ------------------------------------------------------------------
    # 5. Hardware Check Screen
    # ------------------------------------------------------------------
    def _screen_hardware(self) -> None:
        def render(clear: bool = True) -> None:
            d = self.service.diagnostics()
            status = "[bold green]OK[/]" if d.ok else "[bold red]FAIL[/]"
            ver = f"0x{d.version_byte:02X}" if d.version_byte is not None else "N/A"
            lines = [
                f"Status: {status} | {d.chip_name} ({ver})",
                f"SPI: [cyan]{d.spi_path}[/] @ {d.spi_speed_hz // 1000}kHz",
                f"RST: [cyan]G{d.rst_pin}[/] ({d.rst_backend}) | Gain:{d.antenna_gain}",
                "[dim]Direct Wiring (Top Row):[/]",
                "[dim]RST:G22 SCK:G11 MO:G10 MI:G9 SDA:G7[/]",
                "[dim]PWR: 3.3V reg (EXT 5V ON, NO 5V!)[/]",
            ]
            if d.error:
                lines.append(f"[bold red]Err:[/] {d.error[:34]}")
            elif d.hints:
                lines.append(f"[yellow]{d.hints[0][:38]}[/]")
            lines.append("[dim]r:Re-probe Esc:Back[/]")
            self._draw(
                Panel("\n".join(lines), title="[bold white]5. Hardware Check[/]", border_style="cyan", padding=(0, 1)),
                clear_first=clear,
            )

        render(clear=True)
        while True:
            key = _read_key(timeout=0.2)
            if not key:
                continue
            if key in ("ESC", "q", "Q", "BACK"):
                return
            if key in ("r", "R", "ENTER"):
                self.service.reload_driver()
                render(clear=True)

    # ------------------------------------------------------------------
    # 6. Settings Screen
    # ------------------------------------------------------------------
    def _screen_settings(self) -> None:
        sel = 0
        msg = "Enter/Space to cycle, s:Save"
        modes = ["auto", "rc522", "mock"]
        speeds = [500_000, 1_000_000, 2_000_000]

        def rows() -> List[tuple[str, str]]:
            return [
                ("Mode", self.cfg.hardware.mode),
                ("SPI Speed", f"{self.cfg.hardware.spi_speed_hz // 1000} kHz"),
                ("SPI Device", f"CS{self.cfg.hardware.spi_device} (G7)" if self.cfg.hardware.spi_device == 1 else f"CS{self.cfg.hardware.spi_device}"),
                ("RST Pin", f"GPIO{self.cfg.hardware.rst_pin}"),
                ("Ant Gain", f"{self.cfg.hardware.antenna_gain}/7"),
                ("Verify Wr", "ON" if self.cfg.nfc.verify_writes else "OFF"),
                ("Web UI", f"ON :{self.cfg.ui.web_port}" if self.cfg.ui.web_enabled else "OFF"),
            ]

        def render(clear: bool = False) -> None:
            r = rows()
            lines = []
            for idx, (k, v) in enumerate(r):
                text = f"{k:<11}: {v}"
                if idx == sel:
                    lines.append(f"[black on cyan] > {text:<30} [/]")
                else:
                    lines.append(f"   {text}")
            lines.append(f"[yellow]{msg[:72]}[/]")
            lines.append("[dim]Enter:Change s:Save Esc:Back[/]")
            self._draw(
                Panel("\n".join(lines), title="[bold white]6. Settings[/]", border_style="yellow", padding=(0, 1)),
                clear_first=clear,
            )

        render(clear=True)
        while True:
            key = _read_key(timeout=0.2)
            if not key:
                continue
            if key in ("ESC", "q", "Q", "BACK"):
                return
            if key == "UP":
                sel = (sel - 1) % 7
                render(clear=False)
            elif key == "DOWN":
                sel = (sel + 1) % 7
                render(clear=False)
            elif key in ("s", "S"):
                save_config(self.cfg, self.config_path)
                self.service.reload_driver()
                msg = "Saved & reloaded driver!"
                self.status_msg = "Settings saved"
                render(clear=True)
            elif key in ("ENTER", " ", "RIGHT"):
                if sel == 0:
                    i = (modes.index(self.cfg.hardware.mode) + 1) % len(modes) if self.cfg.hardware.mode in modes else 0
                    self.cfg.hardware.mode = modes[i]
                elif sel == 1:
                    i = (speeds.index(self.cfg.hardware.spi_speed_hz) + 1) % len(speeds) if self.cfg.hardware.spi_speed_hz in speeds else 1
                    self.cfg.hardware.spi_speed_hz = speeds[i]
                elif sel == 2:
                    self.cfg.hardware.spi_device = 1  # Keep locked to CS1 (G7) to protect LCD
                    msg = "Locked to CS1 (G7) to protect LCD"
                elif sel == 3:
                    self.cfg.hardware.rst_pin = 22 if self.cfg.hardware.rst_pin != 22 else 3
                elif sel == 4:
                    self.cfg.hardware.antenna_gain = (self.cfg.hardware.antenna_gain + 1) % 8
                    self.service.driver.set_antenna_gain(self.cfg.hardware.antenna_gain)
                elif sel == 5:
                    self.cfg.nfc.verify_writes = not self.cfg.nfc.verify_writes
                elif sel == 6:
                    self.cfg.ui.web_enabled = not self.cfg.ui.web_enabled
                    if self.cfg.ui.web_enabled and not self._web_started and self.start_web_fn:
                        self.start_web_fn()
                        self._web_started = True
                        msg = f"Web UI on :{self.cfg.ui.web_port}"
                render(clear=True)
