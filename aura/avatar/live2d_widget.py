from __future__ import annotations

import logging
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from aura.avatar.live2d_model import expression_names, motion_groups

logger = logging.getLogger(__name__)


class Live2DCharacter(QOpenGLWidget):
    """A rigged Live2D character as AURA's avatar.

    Same contract as ``AvatarCharacter``: ``set_state(name)`` and
    ``set_mouth_open(level)``. States map to the model's expressions (the
    mapping is per model and lives in ``_STATE_EXPRESSIONS``), idle plays
    the model's idle motions, and the mouth is driven directly from the
    speaker's loudness through ``ParamMouthOpenY``. The character looks
    towards the cursor when it hovers over her.
    """

    # Expression per AURA state for the official sample models. Unknown
    # models fall back to whatever expression names they expose, or none.
    _STATE_EXPRESSIONS: dict[str, dict[str, str | None]] = {
        "Haru":   {"idle": "F01", "listening": "F06", "thinking": "F08", "executing": "F01",
                   "speaking": None, "success": "F05", "error": "F04"},
        "Hiyori": {"idle": None, "listening": "F04", "thinking": "F02", "executing": None,
                   "speaking": None, "success": "F03", "error": "F07"},
        "Mao":    {"idle": None, "listening": "exp_02", "thinking": "exp_04", "executing": None,
                   "speaking": None, "success": "exp_01", "error": "exp_06"},
        "Natori": {"idle": None, "listening": "Normal", "thinking": "Surprise", "executing": None,
                   "speaking": None, "success": "Smile", "error": "Sad"},
    }

    def __init__(self, model_json: Path, size: int = 180, *, zoom: float = 2.5, offset_y: float = -1.5,
                 parent=None) -> None:
        super().__init__(parent)
        self._model_json = Path(model_json)
        self._zoom = zoom
        self._offset_y = offset_y
        self._model = None
        self._ready = False
        self._state = "idle"
        self._mouth_target = 0.0
        self._mouth = 0.0
        self._last_idle_motion = 0.0
        self._look = (0.0, 0.0)
        self._live2d = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        # Portrait: the sample characters are roughly 2:3.
        self.setFixedSize(int(size * 1.15), int(size * 1.75))

        self._expressions = expression_names(self._model_json)
        self._motions = motion_groups(self._model_json)
        model_name = self._model_json.stem.split(".")[0]
        self._mapping = self._STATE_EXPRESSIONS.get(model_name, {})

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self._timer.start(1000 // 30)

    # ------------------------------------------------------------------ #
    # Avatar contract                                                      #
    # ------------------------------------------------------------------ #

    def set_state(self, state: str) -> None:
        state = state.lower()
        if state == self._state:
            return
        self._state = state
        self._apply_expression()

    def set_mouth_open(self, value: float) -> None:
        self._mouth_target = max(0.0, min(1.0, float(value)))

    @property
    def ready(self) -> bool:
        return self._ready

    # ------------------------------------------------------------------ #
    # GL lifecycle                                                         #
    # ------------------------------------------------------------------ #

    def initializeGL(self) -> None:
        try:
            import live2d.v3 as live2d

            self._live2d = live2d
            if not getattr(live2d, "_aura_initialised", False):
                live2d.init()
                live2d._aura_initialised = True
            live2d.glInit()
            model = live2d.LAppModel()
            model.LoadModelJson(str(self._model_json))
            model.SetAutoBlinkEnable(True)
            model.SetAutoBreathEnable(True)
            model.Resize(self.width(), self.height())
            # Bust framing: the sample characters are full-body by default.
            model.SetScale(self._zoom)
            model.SetOffsetY(self._offset_y)
            self._model = model
            self._ready = True
            self._apply_expression()
            logger.info("Live2D model loaded: %s (expressions: %s)", self._model_json.name, self._expressions)
        except Exception as exc:
            logger.warning("Live2D unavailable: %s", exc)
            self._ready = False

    def resizeGL(self, w: int, h: int) -> None:
        if self._model is not None:
            self._model.Resize(w, h)

    def paintGL(self) -> None:
        if self._model is None or self._live2d is None:
            return
        try:
            self._live2d.clearBuffer(0.0, 0.0, 0.0, 0.0)
            self._tick_idle_motion()
            self._model.Update()
            # Mouth: ease towards the speaker's level so it never snaps.
            self._mouth += (self._mouth_target - self._mouth) * 0.5
            self._model.SetParameterValue("ParamMouthOpenY", self._mouth, 1.0)
            self._model.Draw()
        except Exception as exc:  # a render hiccup must not kill the UI timer
            logger.debug("Live2D draw failed: %s", exc)

    # ------------------------------------------------------------------ #
    # Behaviour                                                            #
    # ------------------------------------------------------------------ #

    def _apply_expression(self) -> None:
        if self._model is None:
            return
        name = self._mapping.get(self._state)
        try:
            if name and name in self._expressions:
                self._model.SetExpression(name)
            else:
                self._model.ResetExpression()
        except Exception as exc:
            logger.debug("expression failed: %s", exc)

    def _tick_idle_motion(self) -> None:
        """Play one of the model's idle motions now and then; react on success/error."""
        now = time.monotonic()
        if self._state in {"idle", "speaking"} and "Idle" in self._motions and now - self._last_idle_motion > 8.0:
            try:
                self._model.StartRandomMotion("Idle", 1)
            except Exception:
                pass
            self._last_idle_motion = now

    # ------------------------------------------------------------------ #
    # Look at the cursor                                                   #
    # ------------------------------------------------------------------ #

    def mouseMoveEvent(self, event) -> None:
        if self._model is not None:
            try:
                self._model.Drag(event.position().x(), event.position().y())
            except Exception:
                pass
        event.ignore()  # let the window handle dragging

    def leaveEvent(self, event) -> None:
        if self._model is not None:
            try:
                self._model.Drag(self.width() / 2, self.height() / 2)
            except Exception:
                pass
        super().leaveEvent(event)
