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
        self.setToolTip("AURA - Desktop Assistant")

        self.menu = QMenu()
        
        self.toggle_action = QAction("Hide Avatar", self)
        self.toggle_action.triggered.connect(self._toggle_visibility)
        self.menu.addAction(self.toggle_action)

        self.settings_action = QAction("Settings", self)
        self.settings_action.triggered.connect(self._show_settings)
        self.menu.addAction(self.settings_action)

        self.menu.addSeparator()

        self.quit_action = QAction("Quit", self)
        self.quit_action.triggered.connect(QApplication.instance().quit)
        self.menu.addAction(self.quit_action)

        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)

        # Sync initial state
        if not self.settings.get("avatar_visible", True):
            self.main_window.hide()
            self.toggle_action.setText("Show Avatar")

    def _create_icon(self) -> QIcon:
        """The bundled icon, or a programmatic purple orb if it is missing."""
        icon_file = asset_path("aura.ico")
        if icon_file.exists():
            return QIcon(str(icon_file))
        pixmap = QPixmap(32, 32)
        pixmap.fill(QColor(0, 0, 0, 0))  # Transparent
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(109, 93, 251))
        painter.setPen(QColor(255, 255, 255))
        painter.drawEllipse(4, 4, 24, 24)
        painter.end()
        return QIcon(pixmap)

    def _toggle_visibility(self) -> None:
        if self.main_window.isVisible():
            self.main_window.hide()
            self.toggle_action.setText("Show Avatar")
            self.settings.set("avatar_visible", False)
        else:
            self.main_window.show()
            self.toggle_action.setText("Hide Avatar")
            self.settings.set("avatar_visible", True)

    def _show_settings(self) -> None:
        self.settings_panel.show()
        self.settings_panel.raise_()
        self.settings_panel.activateWindow()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._toggle_visibility()
