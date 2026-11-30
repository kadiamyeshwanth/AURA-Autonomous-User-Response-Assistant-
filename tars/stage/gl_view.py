"""Real-time 3D TARS in a QOpenGLWidget (OpenGL 3.3 core via PyOpenGL).

Passes per frame: shadow map from the key light, background, the robot
mirrored under the floor (planar reflection), the semi-transparent floor
over it, then the robot itself. The camera orbits with the mouse; TARS
turns to face it.
"""
from __future__ import annotations

import ctypes
import logging
import math
import time

import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from tars.stage import mathutil as M
from tars.stage import shaders
from tars.stage.animator import TarsAnimator
from tars.stage.rig import Pose, build_parts
from tars.stage.screens import ScreenPainter

logger = logging.getLogger(__name__)

SHADOW_SIZE = 2048

ACCENTS: dict[str, tuple[float, float, float]] = {
    "idle": (0.55, 0.70, 0.82),
    "listening": (0.30, 0.85, 1.00),
    "thinking": (1.00, 0.72, 0.30),
    "executing": (1.00, 0.72, 0.30),
    "speaking": (0.75, 0.90, 1.00),
    "success": (0.40, 1.00, 0.60),
    "error": (1.00, 0.30, 0.25),
}


def surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    fmt.setDepthBufferSize(24)
    fmt.setSamples(4)
    return fmt


def _box_mesh() -> tuple[np.ndarray, np.ndarray]:
    verts, idx = [], []
    for axis in range(3):
        for sign in (-1.0, 1.0):
            n = [0.0, 0.0, 0.0]
            n[axis] = sign
            u, v = [(axis + 1) % 3, (axis + 2) % 3]
            base = len(verts)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = [0.0, 0.0, 0.0]
                p[axis], p[u], p[v] = sign, a, b
                verts.append(p + n)
            idx += [base, base + 1, base + 2, base, base + 2, base + 3]
    return np.array(verts, dtype=np.float32), np.array(idx, dtype=np.uint32)


def _cylinder_mesh(segments: int = 40) -> tuple[np.ndarray, np.ndarray]:
    verts, idx = [], []
    for k in range(segments + 1):
        a = 2 * math.pi * k / segments
        c, s = math.cos(a), math.sin(a)
        verts.append([-1, c, s, 0, c, s])
        verts.append([1, c, s, 0, c, s])
    for k in range(segments):
        i = 2 * k
        idx += [i, i + 1, i + 3, i, i + 3, i + 2]
    for x in (-1.0, 1.0):
        center = len(verts)
        verts.append([x, 0, 0, x, 0, 0])
        for k in range(segments + 1):
            a = 2 * math.pi * k / segments
            verts.append([x, math.cos(a), math.sin(a), x, 0, 0])
        for k in range(segments):
            idx += [center, center + 1 + k, center + 2 + k]
    return np.array(verts, dtype=np.float32), np.array(idx, dtype=np.uint32)


class TarsView(QOpenGLWidget):
    """The robot stage. ``failed`` fires if OpenGL 3.3 can't be used."""

    failed = Signal(str)
    clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFormat(surface_format())
        self.setMinimumSize(320, 320)
        self.animator = TarsAnimator()
        self.screens = ScreenPainter()
        self.ready = False
        self._gl = None
        self._pose = Pose()
        self._last = time.perf_counter()
        self._t = 0.0
        self._screen_t = 0.0
        self._accent = np.array(ACCENTS["idle"], dtype=np.float32)
        # Camera (orbit around TARS).
        self.azimuth = 0.42
        self.elevation = 0.12
        self.distance = 3.05
        self.auto_orbit = True
        self.face_offset = 0.55     # TARS faces a little past the camera: shows its depth
        self.reflections = True
        self.floor_grid = True
        self._drag: QPointF | None = None
        self._press: QPointF | None = None
        self._user_moved_at = -100.0
        self._target = np.array([0.0, 0.46, 0.0], dtype=np.float32)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self._timer.start(16)

    # ---- public API (shared with TarsFallbackView) --------------------------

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

    # ---- GL lifecycle ------------------------------------------------------

    def initializeGL(self) -> None:
        try:
            self._init_gl()
            self.ready = True
            self.animator.arrive(4)
        except Exception as exc:  # no GL 3.3, driver trouble, missing PyOpenGL
            logger.warning("3D TARS unavailable: %s", exc)
            self.ready = False
            QTimer.singleShot(0, lambda: self.failed.emit(str(exc)))

    def _init_gl(self) -> None:
        from OpenGL import GL
        from OpenGL.GL import shaders as gls

        self._gl = GL

        def program(vs: str, fs: str):
            return gls.compileProgram(gls.compileShader(vs, GL.GL_VERTEX_SHADER),
                                      gls.compileShader(fs, GL.GL_FRAGMENT_SHADER), validate=False)

        self._robot = program(shaders.ROBOT_VS, shaders.ROBOT_FS)
        self._shadow = program(shaders.SHADOW_VS, shaders.SHADOW_FS)
        self._floor = program(shaders.FLOOR_VS, shaders.FLOOR_FS)
        self._bg = program(shaders.BG_VS, shaders.BG_FS)
        self._uniforms: dict[tuple[int, str], int] = {}

        self._box = self._upload(*_box_mesh())
        self._cyl = self._upload(*_cylinder_mesh())
        quad = np.array([[-1, 0, -1, 0, 1, 0], [1, 0, -1, 0, 1, 0], [1, 0, 1, 0, 1, 0], [-1, 0, 1, 0, 1, 0]], dtype=np.float32)
        self._quad = self._upload(quad, np.array([0, 1, 2, 0, 2, 3], dtype=np.uint32))
        self._empty_vao = GL.glGenVertexArrays(1)

        # Shadow map.
        self._shadow_tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._shadow_tex)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_DEPTH_COMPONENT24, SHADOW_SIZE, SHADOW_SIZE, 0,
                        GL.GL_DEPTH_COMPONENT, GL.GL_FLOAT, None)
        for pname, value in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                             (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE),
                             (GL.GL_TEXTURE_COMPARE_MODE, GL.GL_COMPARE_REF_TO_TEXTURE),
                             (GL.GL_TEXTURE_COMPARE_FUNC, GL.GL_LEQUAL)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, pname, value)
        self._shadow_fbo = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._shadow_fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_TEXTURE_2D, self._shadow_tex, 0)
        GL.glDrawBuffer(GL.GL_NONE)
        GL.glReadBuffer(GL.GL_NONE)
        if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) != GL.GL_FRAMEBUFFER_COMPLETE:
            raise RuntimeError("shadow framebuffer incomplete")
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())

        # Screen atlas.
        self._screen_tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._screen_tex)
        img = self.screens.image
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, img.width(), img.height(), 0,
                        GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        self._update_screens(0.0)

    def _upload(self, verts: np.ndarray, idx: np.ndarray):
        GL = self._gl
        vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(vao)
        vbo, ebo = GL.glGenBuffers(2)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, verts.nbytes, verts, GL.GL_STATIC_DRAW)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, ebo)
        GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, idx.nbytes, idx, GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 24, ctypes.c_void_p(0))
        GL.glEnableVertexAttribArray(1)
        GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, False, 24, ctypes.c_void_p(12))
        GL.glBindVertexArray(0)
        return vao, len(idx)

    def _loc(self, prog, name: str) -> int:
        key = (int(prog), name)
        if key not in self._uniforms:
            self._uniforms[key] = self._gl.glGetUniformLocation(prog, name)
        return self._uniforms[key]

    def _set(self, prog, name: str, value) -> None:
        GL = self._gl
        loc = self._loc(prog, name)
        if loc < 0:
            return
        if isinstance(value, np.ndarray) and value.shape == (4, 4):
            GL.glUniformMatrix4fv(loc, 1, GL.GL_TRUE, value.astype(np.float32))
        elif isinstance(value, int):
            GL.glUniform1i(loc, value)
        elif isinstance(value, float):
            GL.glUniform1f(loc, value)
        else:
            GL.glUniform3f(loc, *[float(v) for v in value])

    # ---- frame -------------------------------------------------------------

    def paintGL(self) -> None:
        if not self.ready:
            return
        try:
            self._frame()
        except Exception as exc:
            logger.exception("3D render failed")
            self.ready = False
            self.failed.emit(str(exc))

    def _frame(self) -> None:
        GL = self._gl
        now = time.perf_counter()
        dt, self._last = now - self._last, now
        self._t += dt

        if self.auto_orbit and self._t - self._user_moved_at > 6.0 and self._drag is None:
            self.azimuth += (0.42 + 0.30 * math.sin(self._t * 0.06) - self.azimuth) * min(1.0, dt * 0.4)
        self.animator.set_view_yaw(self.azimuth - self.face_offset)
        pose = self.animator.tick(dt)
        self._pose = pose
        want = ACCENTS.get(pose.mode, ACCENTS["idle"])
        self._accent += (np.array(want, dtype=np.float32) - self._accent) * min(1.0, dt * 4)
        if self._t - self._screen_t > 1 / 20:
            self._screen_t = self._t
            self._update_screens(self._t)

        # Camera follows TARS across the floor.
        self._target[0] += (pose.x - self._target[0]) * min(1.0, dt * 2.5)
        self._target[2] += (pose.z - self._target[2]) * min(1.0, dt * 2.5)
        ce = math.cos(self.elevation)
        eye = self._target + self.distance * np.array(
            [math.sin(self.azimuth) * ce, math.sin(self.elevation), math.cos(self.azimuth) * ce], dtype=np.float32)
        dpr = self.devicePixelRatioF()
        w, h = max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr))
        proj = M.perspective(math.radians(30), w / h, 0.05, 40.0)
        view = M.look_at(eye, self._target)
        view_proj = proj @ view

        key = np.array([-0.55, 0.95, 0.62], dtype=np.float32)
        key /= np.linalg.norm(key)
        center = np.array([pose.x, 0.5, pose.z], dtype=np.float32)
        light_vp = M.ortho(-1.3, 1.3, -1.3, 1.3, 0.1, 8.0) @ M.look_at(center + key * 4.0, center)
        parts = build_parts(pose)

        # 1. Shadow map.
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._shadow_fbo)
        GL.glViewport(0, 0, SHADOW_SIZE, SHADOW_SIZE)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(2.0, 4.0)
        GL.glUseProgram(self._shadow)
        self._set(self._shadow, "uLightVP", light_vp)
        for part in parts:
            self._draw_part(self._shadow, part, part.matrix)
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)

        # 2. Main framebuffer.
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
        GL.glViewport(0, 0, w, h)
        GL.glClearColor(0.02, 0.022, 0.025, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        bg = (0.060, 0.066, 0.074)

        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glUseProgram(self._bg)
        self._set(self._bg, "uBgColor", bg)
        self._set(self._bg, "uAccent", self._accent)
        self._set(self._bg, "uAspect", float(w / h))
        GL.glBindVertexArray(self._empty_vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glEnable(GL.GL_DEPTH_TEST)

        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._shadow_tex)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._screen_tex)

        GL.glUseProgram(self._robot)
        self._common_uniforms(self._robot, eye, key, light_vp, view_proj)
        self._set(self._robot, "uShadow", 0)
        self._set(self._robot, "uScreen", 1)
        self._set(self._robot, "uGlow", float(pose.glow))
        self._set(self._robot, "uAlert", float(pose.alert))

        # 3. Reflection (mirrored through the floor).
        if self.reflections:
            mirror = M.scale(1.0, -1.0, 1.0)
            self._set(self._robot, "uReflect", 1.0)
            for part in parts:
                self._draw_robot_part(part, mirror @ part.matrix)

        # 4. Floor, blended over the reflection.
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glUseProgram(self._floor)
        self._common_uniforms(self._floor, eye, key, light_vp, view_proj)
        self._set(self._floor, "uShadow", 0)
        self._set(self._floor, "uRobot", (pose.x, 0.0, pose.z))
        self._set(self._floor, "uBgColor", tuple(v * 0.75 for v in bg))
        self._set(self._floor, "uGrid", 1.0 if self.floor_grid else 0.0)
        vao, count = self._quad
        GL.glBindVertexArray(vao)
        GL.glDrawElements(GL.GL_TRIANGLES, count, GL.GL_UNSIGNED_INT, None)
        GL.glDisable(GL.GL_BLEND)

        # 5. TARS.
        GL.glUseProgram(self._robot)
        self._set(self._robot, "uReflect", 0.0)
        for part in parts:
            self._draw_robot_part(part, part.matrix)
        GL.glBindVertexArray(0)

    def _common_uniforms(self, prog, eye, key, light_vp, view_proj) -> None:
        rim = np.array([0.65, 0.35, -0.75], dtype=np.float32)
        rim /= np.linalg.norm(rim)
        self._set(prog, "uViewProj", view_proj)
        self._set(prog, "uLightVP", light_vp)
        self._set(prog, "uEye", eye)
        self._set(prog, "uKeyDir", key)
        self._set(prog, "uKeyColor", (3.1, 2.95, 2.75))
        self._set(prog, "uRimDir", rim)
        self._set(prog, "uRimColor", (1.1, 1.3, 1.6))
        self._set(prog, "uAccent", self._accent)
        self._set(prog, "uExposure", 1.2)

    def _draw_robot_part(self, part, matrix) -> None:
        prog = self._robot
        self._set(prog, "uMaterial", int(part.material))
        self._set(prog, "uShape", 1 if part.shape == "cylinder" else 0)
        self._set(prog, "uBlock", max(0, part.block))
        self._draw_part(prog, part, matrix)

    def _draw_part(self, prog, part, matrix) -> None:
        GL = self._gl
        self._set(prog, "uModel", matrix)
        self._set(prog, "uHalf", part.half)
        vao, count = self._cyl if part.shape == "cylinder" else self._box
        GL.glBindVertexArray(vao)
        GL.glDrawElements(GL.GL_TRIANGLES, count, GL.GL_UNSIGNED_INT, None)

    def _update_screens(self, t: float) -> None:
        GL = self._gl
        pose = self._pose
        img = self.screens.paint(pose.mode, pose.voice, pose.mic, t)
        data = bytes(img.constBits())
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._screen_tex)
        GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, img.width(), img.height(), GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, data)

    # ---- mouse: orbit, zoom, click ----------------------------------------

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.position()
            self._press = event.position()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            d = event.position() - self._drag
            self._drag = event.position()
            self.azimuth -= d.x() * 0.008
            self.elevation = max(-0.05, min(1.1, self.elevation + d.y() * 0.006))
            self._user_moved_at = self._t
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._press is not None:
            moved = (event.position() - self._press).manhattanLength()
            self._drag = self._press = None
            if moved < 4:
                self.clicked.emit()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.reset_camera()
        self._user_moved_at = -100.0

    def wheelEvent(self, event) -> None:
        self.distance = max(1.2, min(6.0, self.distance * (0.9 if event.angleDelta().y() > 0 else 1.1)))
        self._user_moved_at = self._t

    def stop(self) -> None:
        self._timer.stop()
