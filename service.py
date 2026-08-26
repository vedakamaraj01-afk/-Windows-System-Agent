"""Windows Service wrapper. Install with: python service.py install --startup auto"""
from __future__ import annotations

import os
from pathlib import Path

import servicemanager
import win32event
import win32service
import win32serviceutil

from system_agent.agent import DEFAULT_CONFIG, configure_logging, load_settings, run


class WindowsSystemAgentService(win32serviceutil.ServiceFramework):
    _svc_name_ = "WindowsSystemAgent"
    _svc_display_name_ = "Windows System Agent"
    _svc_description_ = "Authorized system telemetry collection agent."

    def __init__(self, args):
        super().__init__(args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.stop_event)

    def SvcDoRun(self):
        config_path = Path(os.environ.get("WINDOWS_SYSTEM_AGENT_CONFIG", DEFAULT_CONFIG))
        try:
            settings = load_settings(config_path)
            configure_logging(settings)
            run(settings, stop_requested=lambda: win32event.WaitForSingleObject(self.stop_event, 0) == win32event.WAIT_OBJECT_0)
        except Exception as exc:
            servicemanager.LogErrorMsg(f"Windows System Agent failed to start: {exc}")
            raise


if __name__ == "__main__":
    win32serviceutil.HandleCommandLine(WindowsSystemAgentService)
