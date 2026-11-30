"""TARS's motion: state gestures on springs, plus a queue of locomotion moves.

Two layers make up each frame:

* **Locomotion** (kinematic, feet planted): standing, a compass-gait walk
  (the outer pair and the inner pair of slabs take turns as the stance
  legs, the swing pair telescopes in to clear the floor), turning in place
  with a shuffle, and the wheel transform: the slabs slide until the axle
  sits at their middle, then fan out 45 degrees apart into eight spokes
  and roll.
* **Gestures** (one per assistant state, driven through slightly
  under-damped springs so movements start crisply and settle with a small
  mechanical overshoot): idle micro-adjustments, an attentive lean while
  listening, a ticking ripple while thinking, speech-driven emphasis.

Pure Python, no Qt or GL, so it is unit tested directly.
"""
from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass

from tars.stage.rig import INNER, OUTER, PIVOT_Y, WHEEL_RADIUS, WHEEL_SLIDE, Pose, lowest_point

STEP_ANGLE = 0.21        # hip swing per half step (rad)
STEP_TIME = 0.78         # seconds per half step
FOOT_LIFT = 0.035        # swing legs retract this much mid-swing
TURN_SPEED = 1.3         # rad/s
WHEEL_TIME = 1.6         # seconds for the full transform
ROLL_SPEED = 0.55        # m/s


def _ease(p: float) -> float:
    p = min(1.0, max(0.0, p))
    return 0.5 - 0.5 * math.cos(math.pi * p)


def _envelope(t: float, duration: float, attack: float = 0.22, release: float = 0.28) -> float:
    """0 → 1 over the first *attack* share, hold, 1 → 0 over the last *release* share (eased)."""
    p = t / duration
    if p < attack:
        return _ease(p / attack)
    if p > 1 - release:
        return _ease((1 - p) / release)
    return 1.0


def _wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


class Spring:
    """Damped spring towards a target. zeta < 1 overshoots a little: servo feel."""

    def __init__(self, value: float = 0.0, omega: float = 14.0, zeta: float = 0.62) -> None:
        self.value = value
        self.velocity = 0.0
        self.target = value
        self.omega = omega
        self.zeta = zeta

    def update(self, dt: float) -> float:
        steps = max(1, int(math.ceil(dt / 0.008)))
        h = dt / steps
        for _ in range(steps):
            accel = self.omega ** 2 * (self.target - self.value) - 2 * self.zeta * self.omega * self.velocity
            self.velocity += accel * h
            self.value += self.velocity * h
        return self.value


# --------------------------------------------------------------------------- #
# Locomotion moves                                                              #
# --------------------------------------------------------------------------- #

@dataclass
class _Body:
    """Kinematic state carried between moves."""
    x: float = 0.0
    z: float = 0.0
    yaw: float = 0.0
    wheel: float = 0.0       # 0 standing … 1 wheel
    roll: float = 0.0        # wheel rotation angle


class _Move:
    duration = 0.0

    def __init__(self) -> None:
        self.t = 0.0

    def start(self, body: _Body) -> None:  # noqa: B027 - optional hook
        pass

    def apply(self, body: _Body, pose: Pose, dt: float) -> bool:
        """Advance, write the locomotion pose, return True when finished."""
        raise NotImplementedError


class Walk(_Move):
    """*half_steps* half steps forward (or backward when negative), feet planted."""

    def __init__(self, half_steps: int) -> None:
        super().__init__()
        self.n = max(2, abs(half_steps))
        self.dir = 1 if half_steps >= 0 else -1
        self.k = 0               # current half step
        self.start_x = self.start_z = 0.0

    def start(self, body: _Body) -> None:
        self.start_x, self.start_z = body.x, body.z

    def _angles(self, k: int) -> tuple[float, float]:
        s0 = 0.0 if k == 0 else STEP_ANGLE
        s1 = 0.0 if k == self.n - 1 else -STEP_ANGLE
        return s0 * self.dir, s1 * self.dir

    def apply(self, body: _Body, pose: Pose, dt: float) -> bool:
        self.t += dt
        while self.t >= STEP_TIME and self.k < self.n:
            # Bank the finished half step's progress.
            s0, s1 = self._angles(self.k)
            adv = PIVOT_Y * (math.sin(s0) - math.sin(s1))
            body.x += adv * math.sin(body.yaw)
            body.z += adv * math.cos(body.yaw)
            self.t -= STEP_TIME
            self.k += 1
        if self.k >= self.n:
            _stand(pose, body)
            return True
        p = _ease(self.t / STEP_TIME)
        s0, s1 = self._angles(self.k)
        a = s0 + (s1 - s0) * p
        stance, swing = (INNER, OUTER) if self.k % 2 == 0 else (OUTER, INNER)
        lift = FOOT_LIFT * math.sin(math.pi * p)
        for i in stance:
            pose.hips[i] = a
            pose.extend[i] = 0.0
        for i in swing:
            pose.hips[i] = -a
            pose.extend[i] = -lift
        adv = PIVOT_Y * (math.sin(s0) - math.sin(a))
        pose.x = body.x + adv * math.sin(body.yaw)
        pose.z = body.z + adv * math.cos(body.yaw)
        pose.y = PIVOT_Y * math.cos(a)
        pose.yaw = body.yaw
        pose.roll = 0.008 * math.sin(math.pi * p) * (1 if self.k % 2 else -1)
        return False


class Turn(_Move):
    """Rotate in place to *yaw*, shuffling the pairs alternately."""

    def __init__(self, yaw: float) -> None:
        super().__init__()
        self.target = yaw
        self.from_yaw = 0.0

    def start(self, body: _Body) -> None:
        self.from_yaw = body.yaw
        self.delta = _wrap(self.target - body.yaw)
        self.duration = max(0.5, abs(self.delta) / TURN_SPEED)

    def apply(self, body: _Body, pose: Pose, dt: float) -> bool:
        self.t += dt
        p = min(1.0, self.t / self.duration)
        _stand(pose, body)
        pose.yaw = self.from_yaw + self.delta * _ease(p)
        shuffle = math.sin(p * math.pi * max(2, round(self.duration * 2.5)))
        for i in OUTER if shuffle > 0 else INNER:
            pose.extend[i] = -0.018 * abs(shuffle)
            pose.hips[i] = 0.03 * shuffle
        if p >= 1.0:
            body.yaw = _wrap(self.from_yaw + self.delta)
            _stand(pose, body)
            return True
        return False


class Wheel(_Move):
    """Transform into the wheel (on=True) or back to standing."""

    def __init__(self, on: bool) -> None:
        super().__init__()
        self.on = on
        self.duration = WHEEL_TIME

    def apply(self, body: _Body, pose: Pose, dt: float) -> bool:
        self.t += dt
        p = min(1.0, self.t / self.duration)
        body.wheel = p if self.on else 1.0 - p
        _stand(pose, body)
        return p >= 1.0


class Roll(_Move):
    """Roll *distance* metres along the facing direction (wheel mode only)."""

    def __init__(self, distance: float) -> None:
        super().__init__()
        self.distance = distance
        self.duration = max(0.4, abs(distance) / ROLL_SPEED)
        self.done = 0.0

    def apply(self, body: _Body, pose: Pose, dt: float) -> bool:
        self.t += dt
        target = self.distance * _ease(self.t / self.duration)
        step = target - self.done
        self.done = target
        body.x += step * math.sin(body.yaw)
        body.z += step * math.cos(body.yaw)
        body.roll -= step / WHEEL_RADIUS     # rolling forward turns the feet backward
        _stand(pose, body)
        return self.t >= self.duration


class Wait(_Move):
    def __init__(self, seconds: float) -> None:
        super().__init__()
        self.duration = seconds

    def apply(self, body: _Body, pose: Pose, dt: float) -> bool:
        self.t += dt
        _stand(pose, body)
        return self.t >= self.duration


# Spoke angles for the double rimless wheel: left pair 90° apart, right pair offset 45°.
_SPOKES = (0.0, math.pi / 2, math.pi / 4, 3 * math.pi / 4)


def _stand(pose: Pose, body: _Body) -> None:
    """Standing / wheel pose from the body state (feet on the floor)."""
    w = body.wheel
    slide = WHEEL_SLIDE * _ease(min(1.0, w * 2))          # first half: slide to centre the axle
    fan = _ease(max(0.0, w * 2 - 1))                      # second half: fan into spokes
    for i in range(4):
        pose.slide[i] = slide
        pose.extend[i] = 0.0
        pose.hips[i] = fan * (_SPOKES[i] + body.roll) if w > 0 else 0.0
    pose.x, pose.z, pose.yaw = body.x, body.z, body.yaw
    pose.y = PIVOT_Y - slide if fan == 0 else PIVOT_Y - WHEEL_SLIDE + 0.004 * fan
    pose.pitch = pose.roll = 0.0


# --------------------------------------------------------------------------- #
# Animator                                                                      #
# --------------------------------------------------------------------------- #

class TarsAnimator:
    """Feed it the assistant state and audio levels; call tick(dt) for a Pose."""

    STATES = ("idle", "listening", "thinking", "executing", "speaking", "success", "error")

    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self.state = "idle"
        self._state_t = 0.0
        self._t = 0.0
        self._voice = 0.0
        self._voice_target = 0.0
        self._mic = 0.0
        self._mic_target = 0.0
        self._alert = 0.0
        self._view_yaw = 0.0
        self._face_timer = 0.0
        self.follow_camera = True

        self._body = _Body()
        self._moves: deque[_Move] = deque()
        self._move: _Move | None = None

        self._hips = [Spring() for _ in range(4)]
        self._ext = [Spring(omega=18.0) for _ in range(4)]
        self._pitch = Spring(omega=7.0, zeta=0.7)
        self._yaw = Spring(omega=4.0, zeta=0.85)
        self._bob = Spring(omega=10.0)
        self._gesture_weight = Spring(1.0, omega=6.0, zeta=1.0)
        self._fidget: tuple[int, float, float] | None = None   # block, offset, ends_at
        self._next_fidget = 4.0
        self._slide = [Spring(omega=16.0, zeta=0.55) for _ in range(4)]
        self._roll = Spring(omega=9.0, zeta=0.6)
        self._gesture: tuple[str, float] | None = None          # name, started at

    # ---- inputs ------------------------------------------------------------

    def set_state(self, state: str) -> None:
        state = (state or "idle").lower()
        if state not in self.STATES:
            state = "idle"
        if state != self.state:
            self.state = state
            self._state_t = 0.0
            if state == "listening":
                self.attention(0.6)

    def set_voice_level(self, level: float) -> None:
        self._voice_target = max(0.0, min(1.0, float(level)))

    def set_mic_level(self, level: float) -> None:
        self._mic_target = max(0.0, min(1.0, float(level)))

    def set_view_yaw(self, yaw: float) -> None:
        """The camera's azimuth; TARS turns to face whoever is looking."""
        self._view_yaw = yaw

    def attention(self, strength: float = 1.0) -> None:
        """A notification: a quick jolt to attention and a screen flash."""
        self._alert = max(self._alert, strength)
        for s in self._ext:
            s.velocity += 0.25 * strength

    # Body language. Physical TARS builds express themselves mostly by sliding the
    # centre slabs up and down against the outer pair (torso "height") and by small
    # asymmetric shifts, not by big swings; these use the rig's slide joint the same way.
    GESTURES = {"laugh": 1.3, "bow": 2.8, "nod": 1.0, "tilt_left": 2.2, "tilt_right": 2.2,
                "excited": 1.6, "side_side": 2.4, "shrug": 1.3}

    def gesture(self, name: str) -> bool:
        """Play a one-shot gesture over the current state. Ignored while walking or rolling."""
        if name not in self.GESTURES or self.busy or self.in_wheel:
            return False
        self._gesture = (name, self._t)
        return True

    @property
    def gesturing(self) -> str | None:
        return self._gesture[0] if self._gesture else None

    # ---- locomotion --------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self._move is not None or bool(self._moves)

    @property
    def in_wheel(self) -> bool:
        return self._body.wheel > 0.0

    def queue(self, *moves: _Move) -> None:
        self._moves.extend(moves)

    def walk(self, half_steps: int) -> None:
        self.queue(Walk(half_steps))

    def turn_to(self, yaw: float) -> None:
        self.queue(Turn(yaw))

    def arrive(self, half_steps: int = 4) -> None:
        """Start behind the stage and walk to the centre (window opening)."""
        n = max(2, half_steps)
        travel = PIVOT_Y * math.sin(STEP_ANGLE) * (2 * n - 2)
        self._body.z = -travel
        self.walk(n)

    def roll_demo(self) -> None:
        """Transform into the wheel, roll out and back, and stand up again."""
        if self.busy:
            return
        self.queue(Wheel(True), Roll(0.9), Wait(0.3), Roll(-0.9), Wheel(False))

    def stop_moving(self) -> None:
        self._moves.clear()

    # ---- frame -------------------------------------------------------------

    def tick(self, dt: float) -> Pose:
        dt = max(0.0, min(dt, 0.1))
        self._t += dt
        self._state_t += dt
        self._voice += (self._voice_target - self._voice) * min(1.0, dt * 25)
        self._mic += (self._mic_target - self._mic) * min(1.0, dt * 20)
        self._alert = max(0.0, self._alert - dt * 1.4)

        pose = Pose()
        moving = self._advance_moves(pose, dt)
        if not moving:
            self._maybe_face_camera(dt)

        self._gesture_weight.target = 0.0 if (moving or self.in_wheel) else 1.0
        weight = max(0.0, min(1.0, self._gesture_weight.update(dt)))
        hips, ext, pitch, yaw, bob = self._gesture_targets()
        slide, roll, g_hips, g_pitch, g_bob = self._gesture_overlay()
        for i in range(4):
            self._hips[i].target = hips[i] + g_hips[i]
            self._ext[i].target = ext[i]
            self._slide[i].target = slide[i]
            pose.hips[i] += weight * self._hips[i].update(dt)
            pose.extend[i] += weight * self._ext[i].update(dt)
            pose.slide[i] += weight * self._slide[i].update(dt)
        self._roll.target = roll
        pose.roll += weight * self._roll.update(dt)
        pitch += g_pitch
        bob += g_bob
        self._pitch.target, self._yaw.target, self._bob.target = pitch, yaw, bob
        lean = weight * self._pitch.update(dt)
        pose.yaw += weight * self._yaw.update(dt)
        pose.y += weight * self._bob.update(dt)
        # A lean pivots about the feet: every slab tips forward together and
        # the axle travels forward and down, so nothing slides on the floor.
        for i in range(4):
            pose.hips[i] -= lean
        pose.x += PIVOT_Y * math.sin(lean) * math.sin(pose.yaw)
        pose.z += PIVOT_Y * math.sin(lean) * math.cos(pose.yaw)
        pose.y -= PIVOT_Y * (1 - math.cos(lean))
        # Slabs rock on their foot edges when tilted: plant the lowest corner.
        pose.y -= lowest_point(pose)

        pose.mode = self.state
        pose.voice = self._voice
        pose.mic = self._mic
        pose.alert = self._alert
        pose.glow = 1.0 if self.state != "idle" else 0.75 + 0.1 * math.sin(self._t * 1.3)
        return pose

    def _advance_moves(self, pose: Pose, dt: float) -> bool:
        if self._move is None and self._moves:
            self._move = self._moves.popleft()
            self._move.start(self._body)
        if self._move is None:
            _stand(pose, self._body)
            return False
        if self._move.apply(self._body, pose, dt):
            self._move = None
        return True

    def _maybe_face_camera(self, dt: float) -> None:
        if not self.follow_camera or self.in_wheel:
            return
        off = _wrap(self._view_yaw - self._body.yaw)
        if abs(off) > 0.45:
            self._face_timer += dt
            if self._face_timer > 1.2:
                self._face_timer = 0.0
                self.turn_to(self._view_yaw)
        else:
            self._face_timer = 0.0

    # ---- gestures ----------------------------------------------------------

    def _gesture_overlay(self) -> tuple[list[float], float, list[float], float, float]:
        """The active one-shot gesture as offsets: slide[4], roll, hips[4], lean, bob."""
        slide, hips = [0.0] * 4, [0.0] * 4
        roll = lean = bob = 0.0
        if self._gesture is None:
            return slide, roll, hips, lean, bob
        name, started = self._gesture
        duration = self.GESTURES[name]
        t = self._t - started
        if t >= duration:
            self._gesture = None
            return slide, roll, hips, lean, bob
        env = _envelope(t, duration)
        if name == "laugh":                       # the centre slabs bob up in quick bursts
            for i in INNER:
                slide[i] = 0.035 * max(0.0, math.sin(2 * math.pi * t / 0.22)) * env
            lean = -0.03 * env
        elif name == "bow":                       # lower the torso, lean in, hold, come back
            for i in OUTER:
                slide[i] = 0.03 * env
            lean = 0.22 * env
        elif name == "nod":                       # two short forward pulses
            lean = 0.07 * max(0.0, math.sin(2 * math.pi * t / 0.5)) * env
        elif name in ("tilt_left", "tilt_right"):  # one side high, the body leans the other way
            side = 1.0 if name == "tilt_right" else -1.0
            slide[0 if side > 0 else 3] = 0.05 * env
            roll = -0.07 * side * env
        elif name == "excited":                   # outer slabs bounce alternately
            wave = math.sin(2 * math.pi * t / 0.4)
            slide[0] = 0.035 * max(0.0, wave) * env
            slide[3] = 0.035 * max(0.0, -wave) * env
            bob = 0.006 * abs(wave) * env
        elif name == "side_side":                 # rock from side to side
            roll = 0.06 * math.sin(2 * math.pi * t / 0.8) * env
        elif name == "shrug":                     # centre slabs up, outer slabs back a touch
            for i in INNER:
                slide[i] = 0.04 * env
            for i in OUTER:
                hips[i] = -0.04 * env
        return slide, roll, hips, lean, bob

    def _gesture_targets(self) -> tuple[list[float], list[float], float, float, float]:
        t, st = self._t, self._state_t
        hips = [0.0] * 4
        ext = [0.0] * 4
        pitch = yaw = bob = 0.0
        look = max(-0.18, min(0.18, _wrap(self._view_yaw - self._body.yaw)))  # small head-turn towards the viewer
        state = self.state

        if state == "idle":
            for i in range(4):
                hips[i] = 0.007 * math.sin(t * 0.7 + i * 1.7)
            self._update_fidget()
            if self._fidget:
                i, off, _ = self._fidget
                hips[i] += off
            yaw = look * 0.6 + 0.04 * math.sin(t * 0.23)
            bob = 0.0015 * math.sin(t * 1.1)
        elif state == "listening":
            for i in OUTER:
                hips[i] = 0.035 + 0.05 * self._mic
            for i in INNER:
                hips[i] = -0.01 - 0.03 * self._mic
            pitch = 0.045
            yaw = look
        elif state == "thinking":
            for i in range(4):
                raw = 0.055 * math.sin(2.3 * t - i * 0.95)
                hips[i] = round(raw / 0.014) * 0.014       # stepped: a ticking mechanism
            pitch = -0.02
            yaw = 0.14 * math.sin(t * 0.55)
        elif state == "executing":
            beat = 1.0 if math.sin(t * 5.0) > 0 else -1.0
            hips[1], hips[2] = 0.09 * beat, -0.09 * beat
            for i in OUTER:
                hips[i] = -0.02
                ext[i] = 0.006 * (1 + beat)
            pitch = 0.015
            yaw = look * 0.5
        elif state == "speaking":
            v = self._voice
            hips[1] = 0.075 * v * math.sin(t * 3.1)
            hips[2] = -0.075 * v * math.sin(t * 2.7 + 0.8)
            for i in OUTER:
                hips[i] = 0.02 * v
            pitch = 0.02 + 0.03 * v
            bob = 0.004 * v
            yaw = look
        elif state == "success":
            k = max(0.0, 1.0 - st / 1.3)
            fan = math.sin(min(1.0, st / 1.3) * math.pi) * k * 2
            hips[0], hips[3] = 0.22 * fan, -0.22 * fan
            hips[1], hips[2] = -0.10 * fan, 0.10 * fan
            bob = 0.01 * fan
            yaw = look
        elif state == "error":
            decay = math.exp(-st * 2.5)
            for i in range(4):
                hips[i] = 0.05 * decay * math.sin(t * 38 + i * 2.1)
            pitch = -0.06 * (1 - math.exp(-st * 6))
            yaw = look
        if self._alert > 0:
            pitch += 0.05 * self._alert
        return hips, ext, pitch, yaw, bob

    def _update_fidget(self) -> None:
        if self._fidget and self._t > self._fidget[2]:
            self._fidget = None
        if self._fidget is None and self._t > self._next_fidget:
            block = self._rng.randrange(4)
            offset = self._rng.choice((-1, 1)) * self._rng.uniform(0.03, 0.07)
            self._fidget = (block, offset, self._t + self._rng.uniform(0.5, 1.1))
            self._next_fidget = self._t + self._rng.uniform(5.0, 11.0)
