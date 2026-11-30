from __future__ import annotations

import ctypes
import logging

logger = logging.getLogger(__name__)

_ERROR_ALREADY_EXISTS = 183


class SingleInstance:
    """Holds a named Windows mutex so only one TARS desktop app runs at a time.

    Two instances would both open the microphone, both hear the wake word and
    both answer. The mutexes are released automatically when the process
    exits, even on a crash. The name the app used when it was called AURA is
    held too, so an older AURA build and TARS can't run side by side.
    """

    def __init__(self, name: str = "Local\\TARS-Assistant-Desktop",
                 legacy: tuple[str, ...] = ("Local\\AURA-Assistant-Desktop",)) -> None:
        self._names = (name, *legacy)
        self._handles: list[int] = []

    def acquire(self) -> bool:
        """True if this process now owns the instance; False if another already does."""
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        except AttributeError:  # not Windows
            return True
        for name in self._names:
            handle = kernel32.CreateMutexW(None, False, name)
            if not handle:
                logger.warning("CreateMutexW failed for %s; continuing without that guard", name)
                continue
            if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
                kernel32.CloseHandle(handle)
                self.release()
                return False
            self._handles.append(handle)
        return True

    def release(self) -> None:
        handles, self._handles = self._handles, []
        for handle in handles:
            try:
                ctypes.windll.kernel32.CloseHandle(handle)  # type: ignore[attr-defined]
            except Exception:
                pass
