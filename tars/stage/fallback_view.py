"""Software-rendered TARS for machines without OpenGL 3.3.

Same rig and animator as the GL stage, projected with numpy and filled
with QPainter (painter's algorithm, flat shading, screens from the same
atlas). Lower fidelity, identical behaviour and API.
"""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QWidget

from tars.stage import mathutil as M
from tars.stage.animator import TarsAnimator
from tars.stage.rig import BODY, CHROME, GRILLE, RUBBER, SCREEN, TRIM, build_parts
from tars.stage.screens import COL_W, ScreenPainter

_BASE = {BODY: (150, 154, 158), TRIM: (92, 95, 98), GRILLE: (30, 31, 33), SCREEN: (8, 10, 12),
         RUBBER: (14, 14, 14), CHROME: (190, 192, 196)}
_FACES = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
_CORNERS = np.array([[x, y, z, 1.0] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], dtype=np.float32)


class TarsFallbackView(QWidget):
    failed = Signal(str)   # never emitted; same interface as TarsView
    clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 320)
        self.animator = TarsAnimator()
        self.animator.arrive(4)
        self.screens = ScreenPainter()
        self.ready = True
        self.azimuth, self.elevation, self.distance = 0.42, 0.12, 3.05
        self.auto_orbit = True
        self.face_offset = 0.55
        self.reflections = self.floor_grid = True
        self._last = time.perf_counter()
        self._t = 0.0
        self._drag = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self._timer.start(33)

    def set_state(self, state: str) -> None:
        self.animator.set_state(state)

    def set_mouth_open(self, level: float) -> None:
        self.animator.set_voice_level(level)

    def set_mic_level(self, level: float) -> None:
        self.animator.set_mic_level(level)

    def attention(self) -> None:
        self.animator.attention()

    def set_caption(self, text: str) -> None:
        self.screens.set_caption(text)

    def set_readout(self, lines: list[str]) -> None:
        self.screens.readout = lines

    def reset_camera(self) -> None:
        self.azimuth, self.elevation, self.distance = 0.42, 0.12, 3.05

    def stop(self) -> None:
        self._timer.stop()

    def paintEvent(self, _event) -> None:
        now = time.perf_counter()
        dt, self._last = now - self._last, now
        self._t += dt
        self.animator.set_view_yaw(self.azimuth - self.face_offset)
        pose = self.animator.tick(dt)
        atlas = self.screens.paint(pose.mode, pose.voice, pose.mic, self._t)

        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = QRadialGradient(QPointF(w / 2, h * 0.42), max(w, h) * 0.7)
        bg.setColorAt(0, QColor(26, 29, 33))
        bg.setColorAt(1, QColor(8, 9, 11))
        p.fillRect(self.rect(), bg)

        target = np.array([pose.x, 0.46, pose.z])
        ce = math.cos(self.elevation)
        eye = target + self.distance * np.array([math.sin(self.azimuth) * ce, math.sin(self.elevation),
                                                 math.cos(self.azimuth) * ce])
        vp = M.perspective(math.radians(30), w / max(1, h), 0.05, 40.0) @ M.look_at(eye, target)

        def project(pts: np.ndarray) -> np.ndarray:
            clip = pts @ vp.T
            ndc = clip[:, :3] / clip[:, 3:4]
            return np.stack([(ndc[:, 0] + 1) * w / 2, (1 - ndc[:, 1]) * h / 2, clip[:, 3]], axis=1)

        # Floor shadow ellipse.
        foot = project(np.array([[pose.x, 0, pose.z, 1.0]], dtype=np.float32))[0]
        shadow = QRadialGradient(QPointF(foot[0], foot[1]), w * 0.18)
        shadow.setColorAt(0, QColor(0, 0, 0, 150))
        shadow.setColorAt(1, QColor(0, 0, 0, 0))
        p.setBrush(shadow)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(foot[0], foot[1]), w * 0.2, w * 0.05)

        light = np.array([-0.55, 0.95, 0.62])
        light /= np.linalg.norm(light)
        faces = []
        for part in build_parts(pose):
            half = np.array([*part.half, 1.0], dtype=np.float32)
            world = (part.matrix @ (_CORNERS * half).T).T
            screen = project(world)
            middle = world[:, :3].mean(axis=0)
            for face in _FACES:
                center = world[list(face), :3].mean(axis=0)
                n = center - middle          # outward, whatever the winding
                norm = np.linalg.norm(n)
                if norm < 1e-9:
                    continue
                n /= norm
                if np.dot(n, eye - center) <= 0:
                    continue
                depth = float(screen[list(face), 2].mean())
                if part.material in (SCREEN, GRILLE, TRIM):
                    depth -= 0.03          # surface decals draw over the face they sit on
                faces.append((depth, part, face, screen, float(np.dot(n, light))))
        faces.sort(key=lambda f: -f[0])
        for _depth, part, face, screen, lambert in faces:
            r, g, b = _BASE[part.material]
            k = 0.35 + 0.65 * max(0.0, lambert)
            poly = QPolygonF([QPointF(screen[i, 0], screen[i, 1]) for i in face])
            if part.material == SCREEN:
                rect = poly.boundingRect()
                src = QRectF(max(0, part.block) * COL_W, 0, COL_W, atlas.height())
                p.setBrush(QColor(4, 5, 6))
                p.drawPolygon(poly)
                p.drawImage(rect, atlas, src)
                continue
            grad = QLinearGradient(poly.boundingRect().topLeft(), poly.boundingRect().bottomRight())
            grad.setColorAt(0, QColor(min(255, int(r * k * 1.15)), min(255, int(g * k * 1.15)), min(255, int(b * k * 1.15))))
            grad.setColorAt(1, QColor(int(r * k * 0.8), int(g * k * 0.8), int(b * k * 0.8)))
            p.setBrush(grad)
            p.setPen(QColor(0, 0, 0, 90))
            p.drawPolygon(poly)
        p.end()

    def mousePressEvent(self, event) -> None:
        self._drag = self._press = event.position()

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            d = event.position() - self._drag
            self._drag = event.position()
            self.azimuth -= d.x() * 0.008
            self.elevation = max(-0.05, min(1.1, self.elevation + d.y() * 0.006))

    def mouseReleaseEvent(self, event) -> None:
        if self._drag is not None and (event.position() - self._press).manhattanLength() < 4:
            self.clicked.emit()
        self._drag = None

    def mouseDoubleClickEvent(self, _event) -> None:
        self.reset_camera()

    def wheelEvent(self, event) -> None:
        self.distance = max(1.2, min(6.0, self.distance * (0.9 if event.angleDelta().y() > 0 else 1.1)))
