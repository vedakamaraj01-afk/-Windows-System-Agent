from __future__ import annotations

import shutil
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .agent import DEFAULT_CONFIG, configure_logging, load_settings, run


class AgentWindow(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Windows System Agent")
        self.resizable(False, False)
        self.worker: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.status = tk.StringVar(value="Stopped")
        self.config_path = DEFAULT_CONFIG

        frame = ttk.Frame(self, padding=20)
        frame.grid()
        ttk.Label(frame, text="Windows System Agent", font=("Segoe UI", 14, "bold")).grid(column=0, row=0, columnspan=2, sticky="w")
        ttk.Label(frame, text="Authorized device telemetry", foreground="#555555").grid(column=0, row=1, columnspan=2, sticky="w", pady=(0, 16))
        ttk.Label(frame, text="Status:").grid(column=0, row=2, sticky="w")
        ttk.Label(frame, textvariable=self.status).grid(column=1, row=2, sticky="w")
        ttk.Label(frame, text=f"Config: {self.config_path}", wraplength=460).grid(column=0, row=3, columnspan=2, sticky="w", pady=(12, 16))
        self.start_button = ttk.Button(frame, text="Start", command=self.start)
        self.start_button.grid(column=0, row=4, sticky="w")
        self.stop_button = ttk.Button(frame, text="Stop", command=self.stop, state="disabled")
        self.stop_button.grid(column=1, row=4, sticky="w")
        self.protocol("WM_DELETE_WINDOW", self.close)

    def _ensure_config(self) -> bool:
        if self.config_path.exists():
            return True
        source = Path(__file__).resolve().parents[1] / "config.ini.example"
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, self.config_path)
        except OSError as exc:
            messagebox.showerror("Configuration required", f"Could not create {self.config_path}:\n{exc}\n\nCopy config.ini.example there, set the endpoint and token, then start again.")
            return False
        messagebox.showinfo("Configuration created", f"A template was created at:\n{self.config_path}\n\nSet endpoint_url and api_token, then click Start.")
        return False

    def start(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        if not self._ensure_config():
            return
        try:
            settings = load_settings(self.config_path)
            configure_logging(settings)
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Invalid configuration", str(exc))
            return
        self.stop_event.clear()
        self.worker = threading.Thread(target=self._run, args=(settings,), daemon=True)
        self.worker.start()
        self.status.set("Running")
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")

    def _run(self, settings) -> None:
        try:
            run(settings, stop_requested=self.stop_event.is_set)
        except Exception as exc:
            self.after(0, lambda: messagebox.showerror("Agent stopped", str(exc)))
        finally:
            self.after(0, self._set_stopped)

    def _set_stopped(self) -> None:
        self.status.set("Stopped")
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")

    def stop(self) -> None:
        self.stop_event.set()
        self.status.set("Stopping…")

    def close(self) -> None:
        self.stop()
        self.destroy()


def main() -> None:
    app = AgentWindow()
    app.mainloop()
