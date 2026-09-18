from __future__ import annotations

import logging
import logging.handlers
import sys
from aura.config.paths import aura_home


def setup_logging(debug: bool = False) -> None:
    """Configure root logger: console + rotating file at <aura_home>/logs/aura.log."""
    log_dir = aura_home() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "aura.log"

    level = logging.DEBUG if debug else logging.INFO
    fmt = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"

    root = logging.getLogger()
    root.setLevel(level)

    # Console handler (absent under pythonw.exe, where stderr is None)
    console = None
    if sys.stderr is not None:
        console = logging.StreamHandler()
        console.setLevel(level)
        console.setFormatter(logging.Formatter(fmt, datefmt))

    # Rotating file handler (5 MB × 3 files)
    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)  # always verbose in file
    file_handler.setFormatter(logging.Formatter(fmt, datefmt))

    if console is not None:
        root.addHandler(console)
    root.addHandler(file_handler)

    logging.getLogger(__name__).info(
        "AURA logging initialised. Level=%s  Log file=%s",
        logging.getLevelName(level),
        log_file,
    )
