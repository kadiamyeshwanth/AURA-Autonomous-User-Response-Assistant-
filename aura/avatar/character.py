from __future__ import annotations

import logging
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPainterPath
from PySide6.QtWidgets import QWidget

from aura.avatar.animation_manager import AnimationManager

logger = logging.getLogger(__name__)


class AvatarCharacter(QWidget):
    """Transparent PySide6 widget rendering a procedural robot face."""

    def __init__(self, size: int = 180, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        
        self._anim = AnimationManager()
        
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(1000 // 30)  # 30 fps
        
        self._last_tick: float = 0.0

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
        
        # Center coordinates with float offset
        body_y = cy + frame.float_offset

        # 1. Glow
        glow_radius = frame.glow_radius
        glow_c = QColor(*frame.glow_color)
        glow_c.setAlpha(int(frame.glow_alpha))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow_c))
        painter.drawEllipse(QPointF(cx, body_y), glow_radius, glow_radius)

        # 2. Main Body (Orb)
        orb_r = 45.0 * frame.body_scale
        body_c = QColor(*frame.body_color)
        painter.setBrush(QBrush(body_c))
        painter.drawEllipse(QPointF(cx, body_y), orb_r, orb_r)
        
        # Antenna
        if frame.antenna_angle != 0:
            painter.save()
            painter.translate(cx, body_y - orb_r + 5)
            painter.rotate(frame.antenna_angle)
            painter.setPen(QPen(QColor(255, 255, 255, 200), 3))
            painter.drawLine(0, 0, 0, -15)
            painter.setBrush(QBrush(QColor(255, 255, 255)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(0, -15), 4, 4)
            painter.restore()

        # 3. Eyes
        eye_cx = cx + frame.eye_look_x * 8
        eye_cy = body_y - 8 + frame.eye_look_y * 8
        eye_r = 6
        eye_dist = 18
        
        painter.setBrush(QBrush(QColor(*frame.eye_color)))
        
        # Left eye
        le_h = eye_r * frame.left_eye_open
        if le_h > 0:
            painter.drawEllipse(QPointF(eye_cx - eye_dist, eye_cy), eye_r, le_h)
            
        # Right eye
        re_h = eye_r * frame.right_eye_open
        if re_h > 0:
            painter.drawEllipse(QPointF(eye_cx + eye_dist, eye_cy), eye_r, re_h)
            
        # 4. Mouth
        mouth_y = body_y + 12
        mouth_w = 12 * frame.mouth_width
        mouth_h = max(2, 14 * frame.mouth_open)
        
        path = QPainterPath()
        if frame.mouth_smile > 0.1:
            # Smile curve
            path.moveTo(cx - mouth_w, mouth_y)
            path.quadTo(cx, mouth_y + 8 * frame.mouth_smile + mouth_h, cx + mouth_w, mouth_y)
            path.quadTo(cx, mouth_y + 8 * frame.mouth_smile, cx - mouth_w, mouth_y)
        elif frame.mouth_smile < -0.1:
            # Frown curve
            path.moveTo(cx - mouth_w, mouth_y + 4)
            path.quadTo(cx, mouth_y - 8 * abs(frame.mouth_smile) - mouth_h, cx + mouth_w, mouth_y + 4)
            path.quadTo(cx, mouth_y - 8 * abs(frame.mouth_smile), cx - mouth_w, mouth_y + 4)
        else:
            # Neutral / straight open
            path.addRoundedRect(QRectF(cx - mouth_w, mouth_y, mouth_w * 2, mouth_h), 2, 2)
            
        painter.setBrush(QBrush(QColor(*frame.eye_color)))
        painter.drawPath(path)
        
        # 5. Spinner (for Thinking/Executing)
        if frame.spinner_angle > 0:
            painter.save()
            painter.translate(cx, body_y)
            painter.rotate(frame.spinner_angle)
            pen = QPen(QColor(255, 255, 255, 150), 3)
            pen.setDashPattern([2, 4])
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0, 0), orb_r + 6, orb_r + 6)
            painter.restore()
            
        # 6. Sparkles (for Success)
        if frame.sparkle_alpha > 0:
            sparkle_c = QColor(255, 255, 255, int(frame.sparkle_alpha))
            painter.setPen(QPen(sparkle_c, 2))
            painter.drawLine(cx - orb_r - 10, body_y - 10, cx - orb_r - 20, body_y - 20)
            painter.drawLine(cx + orb_r + 10, body_y - 10, cx + orb_r + 20, body_y - 20)

        painter.end()
