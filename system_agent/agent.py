from __future__ import annotations

import argparse
import configparser
import ctypes
from ctypes import wintypes
import json
import logging
import os
from pathlib import Path
import platform
import socket
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
import uuid

import psutil
import requests

from . import __version__

DEFAULT_CONFIG = Path(os.environ.get("PROGRAMDATA", r"C:\\ProgramData")) / "WindowsSystemAgent" / "config.ini"


@dataclass(frozen=True)
class Settings:
    endpoint_url: str
    api_token: str
    interval_seconds: float
    http_timeout_seconds: float
    verify_tls: bool
    collect_active_application: bool
    spool_path: Path
    spool_max_events: int
    log_path: Path
    log_level: str


def load_settings(path: Path) -> Settings:
    parser = configparser.ConfigParser(interpolation=None)
    if not parser.read(path):
        raise FileNotFoundError(f"Configuration not found: {path}")
    section = parser["agent"]
    expand = lambda value: Path(os.path.expandvars(value))
    settings = Settings(
        endpoint_url=section["endpoint_url"].strip(),
        api_token=section["api_token"].strip(),
        interval_seconds=section.getfloat("interval_seconds", fallback=5.0),
        http_timeout_seconds=section.getfloat("http_timeout_seconds", fallback=10.0),
        verify_tls=section.getboolean("verify_tls", fallback=True),
        collect_active_application=section.getboolean("collect_active_application", fallback=True),
        spool_path=expand(section.get("spool_path", "%ProgramData%\\WindowsSystemAgent\\spool.db")),
        spool_max_events=section.getint("spool_max_events", fallback=10_000),
        log_path=expand(section.get("log_path", "%ProgramData%\\WindowsSystemAgent\\agent.log")),
        log_level=section.get("log_level", "INFO").upper(),
    )
    if not settings.endpoint_url.startswith("https://"):
        raise ValueError("endpoint_url must use HTTPS")
    if not settings.api_token or settings.api_token == "REPLACE_ME":
        raise ValueError("Set a non-placeholder api_token")
    if settings.interval_seconds < 1:
        raise ValueError("interval_seconds must be at least 1")
    return settings


def configure_logging(settings: Settings) -> None:
    settings.log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(settings.log_path, encoding="utf-8"), logging.StreamHandler()],
    )


class Spool:
    def __init__(self, path: Path, max_events: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.max_events = max_events
        self.conn.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        self.conn.commit()

    def add(self, payload: dict[str, Any]) -> None:
        self.conn.execute("INSERT INTO events(payload) VALUES (?)", (json.dumps(payload, separators=(",", ":")),))
        self.conn.execute("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT ?)", (self.max_events,))
        self.conn.commit()

    def oldest(self) -> tuple[int, dict[str, Any]] | None:
        row = self.conn.execute("SELECT id, payload FROM events ORDER BY id LIMIT 1").fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def remove(self, event_id: int) -> None:
        self.conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
        self.conn.commit()


def _drive(path: str) -> dict[str, Any]:
    try:
        usage = psutil.disk_usage(path)
        return {"present": True, "total_bytes": usage.total, "free_bytes": usage.free, "usage_percent": usage.percent}
    except OSError:
        return {"present": False}


def _active_application() -> dict[str, Any] | None:
    if os.name != "nt":
        return None
    try:
        # Services run in Session 0 and cannot observe a user's desktop.  A
        # scheduled task started at logon has a non-zero interactive session.
        session_id = wintypes.DWORD()
        if not ctypes.windll.kernel32.ProcessIdToSessionId(ctypes.windll.kernel32.GetCurrentProcessId(), ctypes.byref(session_id)) or session_id.value == 0:
            return None
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, len(title))
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = None
        try:
            name = psutil.Process(pid.value).name()
        except (psutil.Error, OSError):
            pass
        return {"title": title.value or None, "process_name": name, "pid": pid.value or None}
    except (AttributeError, OSError):
        return None


def collect_snapshot(settings: Settings) -> dict[str, Any]:
    memory = psutil.virtual_memory()
    users = sorted({u.name for u in psutil.users() if u.name})
    return {
        "schema_version": 1,
        "event_id": str(uuid.uuid4()),
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "agent": {"name": "windows-system-agent", "version": __version__},
        "host": {"device_id": str(uuid.getnode()), "hostname": socket.gethostname(), "os": platform.platform()},
        "logged_in_users": users,
        "cpu": {"usage_percent": psutil.cpu_percent(interval=0.2), "logical_cores": psutil.cpu_count(logical=True)},
        "memory": {"total_bytes": memory.total, "available_bytes": memory.available, "usage_percent": memory.percent},
        "drives": {"C:": _drive("C:\\"), "D:": _drive("D:\\")},
        "active_application": _active_application() if settings.collect_active_application else None,
    }


def send(settings: Settings, payload: dict[str, Any]) -> None:
    response = requests.post(settings.endpoint_url, json=payload, headers={"Authorization": f"Bearer {settings.api_token}"}, timeout=settings.http_timeout_seconds, verify=settings.verify_tls)
    response.raise_for_status()


def run(settings: Settings, once: bool = False, stop_requested=lambda: False) -> None:
    spool = Spool(settings.spool_path, settings.spool_max_events)
    backoff = 1.0
    while not stop_requested():
        spool.add(collect_snapshot(settings))
        queued = spool.oldest()
        if queued:
            event_id, payload = queued
            try:
                send(settings, payload)
                spool.remove(event_id)
                backoff = 1.0
            except requests.RequestException as exc:
                logging.warning("Delivery failed; retaining event for retry: %s", exc)
                if once:
                    return
                time.sleep(min(backoff, settings.interval_seconds))
                backoff = min(backoff * 2, 300.0)
                continue
        if once:
            return
        time.sleep(settings.interval_seconds)


def main() -> None:
    argument_parser = argparse.ArgumentParser(description="Authorized Windows system telemetry agent")
    argument_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    argument_parser.add_argument("--once", action="store_true", help="collect and attempt one delivery")
    args = argument_parser.parse_args()
    settings = load_settings(args.config)
    configure_logging(settings)
    run(settings, once=args.once)
