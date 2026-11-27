"""One palette and stylesheet for every AURA window: graphite, steel, one accent."""
from __future__ import annotations

TEXT = "#D6E2EA"
DIM = "#6B7A86"
FAINT = "#3A444D"
PANEL = "rgba(12, 14, 17, 205)"
BORDER = "rgba(160, 180, 195, 38)"
ACCENT = "#9CC9E6"

STATE_COLORS = {
    "idle": "#8FA3B3",
    "listening": "#4FD8FF",
    "thinking": "#FFB84D",
    "executing": "#FFB84D",
    "speaking": "#BFE6FF",
    "success": "#66F09A",
    "error": "#FF5A4D",
}

STATE_LABELS = {
    "idle": "STANDING BY",
    "listening": "LISTENING",
    "thinking": "THINKING",
    "executing": "EXECUTING",
    "speaking": "SPEAKING",
    "success": "DONE",
    "error": "FAULT",
}

MONO = "'Cascadia Mono', 'Consolas', monospace"

SHEET = f"""
QWidget {{
    color: {TEXT};
    font-family: 'Segoe UI';
    font-size: 9pt;
}}
QDialog, QWidget#settingsWindow {{ background-color: #0B0D10; }}
QLabel {{ background: transparent; color: {TEXT}; }}
QLabel[role="dim"] {{ color: {DIM}; }}
QLabel[role="caps"] {{ color: {DIM}; font-family: {MONO}; font-size: 8pt; letter-spacing: 2px; }}
QGroupBox {{
    color: {ACCENT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 10px;
    font-family: {MONO};
    font-size: 8pt;
    letter-spacing: 2px;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
QComboBox, QLineEdit, QSpinBox {{
    background-color: rgba(255, 255, 255, 10);
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 4px 8px;
    min-height: 22px;
    selection-background-color: rgba(156, 201, 230, 90);
}}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus {{ border: 1px solid rgba(156, 201, 230, 160); }}
QComboBox::drop-down {{ border: none; }}
QComboBox QAbstractItemView {{ background-color: #14181C; color: {TEXT}; selection-background-color: rgba(156, 201, 230, 70); }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border-radius: 3px; border: 1px solid rgba(156, 201, 230, 110); background: transparent; }}
QCheckBox::indicator:checked {{ background: rgba(156, 201, 230, 200); }}
QSlider::groove:horizontal {{ height: 2px; background: rgba(255, 255, 255, 40); }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; }}
QSlider::handle:horizontal {{ width: 10px; height: 18px; margin: -8px 0; background: #E6EEF3; border-radius: 2px; }}
QPushButton {{
    background: rgba(255, 255, 255, 12);
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 5px 14px;
}}
QPushButton:hover {{ background: rgba(156, 201, 230, 40); border-color: rgba(156, 201, 230, 120); }}
QPushButton:pressed {{ background: rgba(156, 201, 230, 70); }}
QPushButton:checked {{ background: rgba(156, 201, 230, 55); border-color: rgba(156, 201, 230, 160); }}
QPushButton[role="icon"] {{ padding: 4px 8px; font-family: {MONO}; font-size: 8pt; letter-spacing: 1px; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 6px; }}
QScrollBar::handle:vertical {{ background: rgba(255, 255, 255, 40); border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QToolTip {{ background: #14181C; color: {TEXT}; border: 1px solid {BORDER}; }}
"""


def dark_title_bar(widget) -> None:
    """Ask Windows 10/11 for a dark caption bar on *widget* (best effort)."""
    try:
        import ctypes

        hwnd = int(widget.winId())
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass
