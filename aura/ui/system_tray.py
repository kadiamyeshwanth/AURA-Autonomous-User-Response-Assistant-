from __future__ import annotations

from PySide6.QtGui import QAction, QIcon, QPainter, QColor, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QApplication

from aura.config.paths import asset_path
from aura.config.settings import get_settings


class SystemTray(QSystemTrayIcon):
    """System tray integration for AURA."""

    def __init__(self, main_window, settings_panel, parent=None) -> None:
        super().__init__(parent)
        self.main_window = main_window
        self.settings_panel = settings_panel
        self.settings = get_settings()

        self.setIcon(self._create_icon())
        self.setToolTip("AURA — TARS-class assistant")

        self.menu = QMenu()
        
        self.toggle_action = QAction("Hide AURA", self)
        self.toggle_action.triggered.connect(self._toggle_visibility)
        self.menu.addAction(self.toggle_action)

        self.settings_action = QAction("Settings", self)
        self.settings_action.triggered.connect(self.show_settings)
        self.menu.addAction(self.settings_action)

        self.menu.addSeparator()

        self.quit_action = QAction("Quit", self)
        self.quit_action.triggered.connect(QApplication.instance().quit)
        self.menu.addAction(self.quit_action)

        self.setContextMenu(self.menu)
        self.menu.aboutToShow.connect(
            lambda: self.toggle_action.setText("Hide AURA" if self.main_window.isVisible() else "Show AURA"))
        self.activated.connect(self._on_activated)

        # Sync initial state
        if not self.settings.get("window_visible", True):
            self.toggle_action.setText("Show AURA")

    def _create_icon(self) -> QIcon:
        """The bundled icon, or four drawn slabs if it is missing."""
        icon_file = asset_path("aura.ico")
        if icon_file.exists():
            return QIcon(str(icon_file))
        pixmap = QPixmap(32, 32)
        pixmap.fill(QColor(0, 0, 0, 0))  # Transparent
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(20, 22, 25))
        painter.setBrush(QColor(170, 176, 182))
        for i in range(4):
            painter.drawRect(5 + i * 6, 3, 5, 26)
        painter.end()
        return QIcon(pixmap)

    def _toggle_visibility(self) -> None:
        if self.main_window.isVisible():
            self.main_window.hide()
            self.toggle_action.setText("Show AURA")
            self.settings.set("window_visible", False)
        else:
            self.main_window.show()
            self.main_window.raise_()
            self.main_window.activateWindow()
            self.toggle_action.setText("Hide AURA")
            self.settings.set("window_visible", True)

    def show_settings(self) -> None:
        self.settings_panel.show()
        self.settings_panel.raise_()
        self.settings_panel.activateWindow()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._toggle_visibility()
        elif reason == QSystemTrayIcon.ActivationReason.Trigger and not self.main_window.isVisible():
            self._toggle_visibility()
