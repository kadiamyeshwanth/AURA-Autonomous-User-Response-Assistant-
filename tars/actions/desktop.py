from __future__ import annotations

import socket
import time

from tars.actions.results import ExecutionResult


class DesktopAction:
    """Read-only desktop diagnostics and safe foreground-window controls."""

    def __init__(self, *, dry_run: bool = False) -> None:
        self._dry_run = dry_run

    def clipboard(self) -> ExecutionResult:
        try:
            import win32clipboard

            win32clipboard.OpenClipboard()
            try:
                if not win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
                    return ExecutionResult(False, "Your clipboard does not contain text.")
                text = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
            finally:
                win32clipboard.CloseClipboard()
        except Exception as exc:
            return ExecutionResult(False, f"I couldn't read the clipboard: {exc}")

        safe_preview = " ".join(str(text).split())
        if len(safe_preview) > 300:
            safe_preview = safe_preview[:297] + "..."
        return ExecutionResult(True, f"Your clipboard says: {safe_preview}")

    def network_status(self) -> ExecutionResult:
        try:
            with socket.create_connection(("1.1.1.1", 53), timeout=2):
                return ExecutionResult(True, "You are connected to the internet.")
        except OSError:
            return ExecutionResult(False, "I couldn't reach the internet. Check your Wi-Fi or network connection.")

    def ip_address(self) -> ExecutionResult:
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.connect(("8.8.8.8", 80))
                address = probe.getsockname()[0]
            finally:
                probe.close()
            return ExecutionResult(True, f"Your local IP address is {address}.")
        except OSError:
            return ExecutionResult(False, "I couldn't determine your local IP address.")

    def top_processes(self) -> ExecutionResult:
        try:
            import psutil
            processes = []
            # cpu_percent needs two samples; prime every process, wait, then read.
            for process in psutil.process_iter(["name"]):
                try:
                    process.cpu_percent(None)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            time.sleep(0.5)
            cores = psutil.cpu_count() or 1
            for process in psutil.process_iter(["name", "cpu_percent", "memory_info"]):
                info = process.info
                if (info.get("name") or "").lower() == "system idle process":
                    continue
                cpu = float(info.get("cpu_percent") or 0) / cores
                memory = int(getattr(info.get("memory_info"), "rss", 0))
                processes.append((cpu, memory, info.get("name") or "unknown"))
            top_cpu = sorted(processes, reverse=True)[:3]
            top_memory = sorted(processes, key=lambda item: item[1], reverse=True)[:3]
        except Exception as exc:
            return ExecutionResult(False, f"I couldn't inspect running processes: {exc}")

        cpu_text = ", ".join(f"{name} ({cpu:.0f}% CPU)" for cpu, _, name in top_cpu)
        memory_text = ", ".join(f"{name} ({memory // (1024 * 1024)} MB)" for _, memory, name in top_memory)
        return ExecutionResult(True, f"Top CPU users: {cpu_text}. Top memory users: {memory_text}.")

    def switch_window(self, target: str) -> ExecutionResult:
        try:
            import win32con
            import win32gui
        except ImportError:
            return ExecutionResult(False, "Window switching needs pywin32. Run: python -m pip install -r requirements.txt")

        wanted = target.lower().strip()
        matches: list[tuple[int, str]] = []

        def collect(hwnd: int, _extra: object) -> None:
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd).strip()
                if title and wanted in title.lower():
                    matches.append((hwnd, title))

        win32gui.EnumWindows(collect, None)
        if not matches:
            return ExecutionResult(False, f"I couldn't find an open window matching '{target}'.")
        hwnd, title = matches[0]
        if self._dry_run:
            return ExecutionResult(True, f"I would switch to {title}.")
        try:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            return ExecutionResult(True, f"Switched to {title}.")
        except Exception as exc:
            return ExecutionResult(False, f"I found {title}, but Windows would not focus it: {exc}")
