"""Terminal TUI and optional companion Flask Web UI."""

from .dashboard import DashboardUI, get_local_ip
from .web import create_web_app, start_web_viewer

__all__ = ["DashboardUI", "create_web_app", "get_local_ip", "start_web_viewer"]
