from __future__ import annotations

import logging
import math
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from aura.avatar.animation_manager import AnimationManager

logger = logging.getLogger(__name__)


class JarvisAvatar(QWidget):
    """Transparent PySide6 widget rendering a J.A.R.V.I.S style arc reactor HUD."""

    def __init__(self, size: int = 180, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        
        self._anim = AnimationManager()
        
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(1000 // 30)  # 30 fps
        
        self._rotation_angle = 0.0

    def set_state(self, state: str) -> None:
        """Update animation state (idle, listening, etc.)."""
        self._anim.set_state(state)

    def set_mouth_open(self, value: float) -> None:
        """Drive lip sync from 0.0 to 1.0."""
        self._anim.set_mouth_open(value)

    def _on_tick(self) -> None:
        self.update()

    def paintEvent(self, event) -> None:
        # Advance animation by ~33ms
        frame = self._anim.tick(1.0 / 30.0)
        
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        cx, cy = self.width() / 2, self.height() / 2
        
        # Apply global shake
        cx += frame.shake_x
        cy += frame.float_offset

        # Base radius based on scale
        base_r = 60.0 * frame.body_scale
        
        # Determine intensity based on mouth_open (speaking) and glow_alpha
        intensity = max(0.2, frame.mouth_open)
        if frame.glow_alpha > 0:
            intensity = max(intensity, frame.glow_alpha / 255.0)

        # Base cyan color for J.A.R.V.I.S
        jarvis_cyan = QColor(0, 220, 255)
        
        # 1. Outer Glow
        glow_radius = base_r + 20 + (10 * intensity)
        glow_c = QColor(0, 200, 255, int(100 * intensity))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow_c))
        painter.drawEllipse(QPointF(cx, cy), glow_radius, glow_radius)

        # 2. Outer Ring (Thick)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        pen_outer = QPen(jarvis_cyan, 4)
        painter.setPen(pen_outer)
        painter.drawEllipse(QPointF(cx, cy), base_r, base_r)

        # 3. Rotating Dashed Ring (Inner)
        self._rotation_angle += 2.0 + (5.0 * intensity)
        if self._rotation_angle > 360:
            self._rotation_angle -= 360

        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._rotation_angle)
        
        dashed_pen = QPen(QColor(0, 255, 255, 200), 6)
        dashed_pen.setDashPattern([3, 3])
        painter.setPen(dashed_pen)
        painter.drawEllipse(QPointF(0, 0), base_r - 10, base_r - 10)
        painter.restore()
        
        # 4. Reverse Rotating Dashed Ring (Inner 2)
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(-self._rotation_angle * 0.8)
        
        dashed_pen2 = QPen(QColor(0, 150, 255, 180), 3)
        dashed_pen2.setDashPattern([5, 5])
        painter.setPen(dashed_pen2)
        painter.drawEllipse(QPointF(0, 0), base_r - 20, base_r - 20)
        painter.restore()

        # 5. Solid Center Core
        core_r = 15 + (10 * intensity)
        core_color = QColor(150, 240, 255, 255)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(core_color))
        painter.drawEllipse(QPointF(cx, cy), core_r, core_r)

        # 6. Spinner (for Thinking/Executing)
        if frame.spinner_angle > 0:
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(frame.spinner_angle)
            pen = QPen(QColor(255, 255, 255, 200), 3)
            pen.setDashPattern([1, 4])
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0, 0), base_r + 15, base_r + 15)
            painter.restore()
            
        # 7. Sparkles (for Success)
        if frame.sparkle_alpha > 0:
            sparkle_c = QColor(0, 255, 255, int(frame.sparkle_alpha))
            painter.setPen(QPen(sparkle_c, 3))
            painter.drawLine(cx - base_r - 15, cy - 15, cx - base_r - 25, cy - 25)
            painter.drawLine(cx + base_r + 15, cy - 15, cx + base_r + 25, cy - 25)

        painter.end()
