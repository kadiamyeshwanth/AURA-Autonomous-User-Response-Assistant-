from __future__ import annotations

import ctypes
import logging

logger = logging.getLogger(__name__)

_ERROR_ALREADY_EXISTS = 183


class SingleInstance:
    """Holds a named Windows mutex so only one AURA desktop app runs at a time.

    Two instances would both open the microphone, both hear the wake word and
    both answer — "why are there two auras responding to me?". The mutex is
    released automatically when the process exits, even on a crash.
    """

    def __init__(self, name: str = "Local\\AURA-Assistant-Desktop") -> None:
        self._name = name
        self._handle = None

    def acquire(self) -> bool:
        """True if this process now owns the instance; False if another already does."""
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        except AttributeError:  # not Windows
            return True
        handle = kernel32.CreateMutexW(None, False, self._name)
        if not handle:
            logger.warning("CreateMutexW failed; continuing without the single-instance guard")
            return True
        if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)  # type: ignore[attr-defined]
            finally:
                self._handle = None
