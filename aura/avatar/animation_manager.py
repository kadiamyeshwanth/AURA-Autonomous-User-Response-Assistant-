from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class AvatarFrame:
    """Snapshot of all animated values at a single render tick."""
    # Body
    float_offset: float = 0.0       # vertical floating (-1..1)
    glow_radius: float = 60.0       # outer glow ring radius
    glow_alpha: float = 180.0       # glow opacity (0-255)
    body_scale: float = 1.0         # overall body scale

    # Eyes
    left_eye_open: float = 1.0      # 0=closed, 1=fully open
    right_eye_open: float = 1.0
    eye_look_x: float = 0.0         # -1..1 horizontal gaze
    eye_look_y: float = 0.0         # -1..1 vertical gaze
    blink_timer: float = 0.0

    # Mouth
    mouth_open: float = 0.0         # 0=closed, 1=fully open (lip sync)
    mouth_smile: float = 0.0        # 0=neutral, 1=smile, -1=frown
    mouth_width: float = 1.0        # scale factor

    # Extras
    spinner_angle: float = 0.0      # for THINKING state
    sparkle_alpha: float = 0.0      # for SUCCESS state
    shake_x: float = 0.0            # for ERROR state
    antenna_angle: float = 0.0      # listening antenna wobble

    # Colors (RGBA tuples)
    body_color: tuple = (109, 93, 251, 255)    # default violet
    eye_color: tuple = (255, 255, 255, 255)
    glow_color: tuple = (109, 93, 251, 120)


class AnimationManager:
    """Drives all animated values in AvatarFrame at 30fps.

    Each call to ``tick(dt)`` advances animation state by *dt* seconds.
    The result is a fully computed ``AvatarFrame`` ready for the renderer.
    """

    # State-specific color palettes  (body_rgb, glow_rgb) — J.A.R.V.I.S cyan theme
    _COLORS = {
        "idle":      ((0, 180, 220),  (0, 180, 220)),
        "listening": ((0, 220, 255),  (0, 220, 255)),
        "thinking":  ((0, 160, 220),  (0, 160, 220)),
        "executing": ((0, 200, 240),  (0, 200, 240)),
        "speaking":  ((80, 230, 255), (80, 230, 255)),
        "success":   ((60, 220, 160), (60, 220, 160)),
        "error":     ((220, 60, 60),  (220, 60, 60)),
    }

    def __init__(self) -> None:
        self._t: float = 0.0          # global time accumulator
        self._state: str = "idle"
        self._frame = AvatarFrame()
        self._blink_interval: float = 3.5
        self._next_blink: float = 3.5
        self._blinking: bool = False
        self._blink_t: float = 0.0
        self._error_shakes: int = 0
        self._target_mouth: float = 0.0   # driven externally by lip sync

    def set_state(self, state: str) -> None:
        self._state = state.lower()

    def set_mouth_open(self, value: float) -> None:
        """External lip-sync driver: 0.0 (closed) → 1.0 (fully open)."""
        self._target_mouth = max(0.0, min(1.0, value))

    def tick(self, dt: float) -> AvatarFrame:
        """Advance animation by *dt* seconds and return current frame."""
        self._t += dt
        t = self._t
        state = self._state
        f = self._frame

        # ---- Colors ----
        body_rgb, glow_rgb = self._COLORS.get(state, self._COLORS["idle"])
        f.body_color = (*body_rgb, 255)
        f.glow_color = (*glow_rgb, 100)

        # ---- Floating ----
        f.float_offset = math.sin(t * 1.4) * 6.0

        # ---- Glow pulse ----
        f.glow_radius = 58 + math.sin(t * 2.0) * 4
        f.glow_alpha = 90 + math.sin(t * 1.8) * 30

        # ---- Blink ----
        self._tick_blink(dt)
        if not self._blinking:
            f.left_eye_open = 1.0
            f.right_eye_open = 1.0

        # ---- State-specific animations ----
        if state == "idle":
            f.mouth_open = 0.0
            f.mouth_smile = 0.3
            f.spinner_angle = 0.0
            f.sparkle_alpha = 0.0
            f.shake_x = 0.0
            f.antenna_angle = math.sin(t * 0.8) * 5

        elif state == "listening":
            f.mouth_open = 0.1
            f.mouth_smile = 0.5
            f.antenna_angle = math.sin(t * 4.0) * 15   # rapid wobble
            f.glow_radius += 5
            f.glow_alpha = min(200, f.glow_alpha + 40)
            f.left_eye_open = 1.0
            f.right_eye_open = 1.0
            f.eye_look_x = math.sin(t * 2) * 0.15

        elif state == "thinking":
            f.mouth_open = 0.0
            f.mouth_smile = 0.0
            f.spinner_angle = (t * 200) % 360
            f.eye_look_x = math.sin(t * 0.7) * 0.3
            f.eye_look_y = -0.2
            f.antenna_angle = math.sin(t * 1.5) * 8

        elif state == "executing":
            f.mouth_open = 0.05
            f.mouth_smile = 0.1
            f.spinner_angle = (t * 300) % 360
            f.glow_alpha = min(220, f.glow_alpha + 60)

        elif state == "speaking":
            # Lip sync: smoothly approach target
            f.mouth_open += (self._target_mouth - f.mouth_open) * 0.4
            f.mouth_smile = 0.2
            f.eye_look_x = 0.0
            f.eye_look_y = 0.0
            f.antenna_angle = math.sin(t * 3.0) * 10

        elif state == "success":
            f.mouth_open = 0.2
            f.mouth_smile = 1.0
            f.sparkle_alpha = (math.sin(t * 5) + 1) / 2 * 200
            f.float_offset += math.sin(t * 4) * 3    # extra bounce
            f.shake_x = 0.0

        elif state == "error":
            f.mouth_smile = -0.8
            f.mouth_open = 0.1
            f.sparkle_alpha = 0.0
            f.shake_x = math.sin(t * 30) * 4 * max(0, 1 - (t % 2))
            f.eye_look_y = 0.2

        return f

    def _tick_blink(self, dt: float) -> None:
        if not self._blinking:
            self._next_blink -= dt
            if self._next_blink <= 0:
                self._blinking = True
                self._blink_t = 0.0
        else:
            self._blink_t += dt
            progress = self._blink_t / 0.18   # 180ms blink
            if progress < 0.5:
                v = 1.0 - progress * 2
            else:
                v = (progress - 0.5) * 2
            self._frame.left_eye_open = max(0.0, min(1.0, v))
            self._frame.right_eye_open = self._frame.left_eye_open
            if self._blink_t >= 0.18:
                self._blinking = False
                self._next_blink = 3.0 + (hash(int(self._t * 100)) % 30) / 10
