"""TARS's mechanical rig: dimensions, parts and the pose → part-transform solve.

TARS is four tall rectangular slabs ("plank" legs) hung side by side on one
horizontal hip axle near the top. Each slab swings about that axle, slides
along its own length (which puts the axle at the slab's middle for wheel
mode) and telescopes its lower section. Everything here is plain numpy, so
both renderers (GL and the software fallback) and the tests share it.

Units are metres-ish with the robot normalised to 1.0 tall. Proportions
follow on-screen TARS and scale replicas: roughly 2.5 : 1 height to overall
width, slabs much deeper than they are wide, hip axle about 4/5 of the way up.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from tars.stage import mathutil as M

HEIGHT = 1.0
BLOCK_W = 0.094          # each slab's width (left-right)
GAP = 0.008              # gap between slabs, where the axle shows
DEPTH = 0.235            # front-to-back
PIVOT_Y = 0.78           # hip axle height when standing
UPPER_TOP = HEIGHT - PIVOT_Y   # slab top above the axle
SPLIT = -0.30            # upper/lower section seam, relative to the axle
FOOT = 0.016             # rubber foot pad thickness
WHEEL_SLIDE = 0.28       # slide that centres the axle on the slab (wheel mode)
WHEEL_RADIUS = PIVOT_Y - WHEEL_SLIDE

# Materials understood by the shaders.
BODY, TRIM, GRILLE, SCREEN, RUBBER, CHROME = range(6)

OUTER, INNER = (0, 3), (1, 2)


def block_x(i: int) -> float:
    return (i - 1.5) * (BLOCK_W + GAP)


@dataclass
class Pose:
    """Every degree of freedom the renderer needs for one frame."""
    hips: list[float] = field(default_factory=lambda: [0.0] * 4)     # forward swing (rad): + puts the foot ahead
    slide: list[float] = field(default_factory=lambda: [0.0] * 4)    # slab slides up along its length (m)
    extend: list[float] = field(default_factory=lambda: [0.0] * 4)   # lower section telescopes down (m)
    x: float = 0.0
    y: float = PIVOT_Y       # axle height
    z: float = 0.0
    yaw: float = 0.0         # 0 faces +z (the default camera)
    pitch: float = 0.0       # whole-body lean, + leans forward
    roll: float = 0.0        # side tilt
    # Screen drive (read by the screen painter)
    mode: str = "idle"
    voice: float = 0.0
    mic: float = 0.0
    glow: float = 1.0
    alert: float = 0.0       # 0..1 flash for notifications / attention


@dataclass(frozen=True)
class Part:
    matrix: np.ndarray       # part space (unit box -1..1 scaled by half) → world
    half: tuple[float, float, float]
    material: int
    block: int               # -1 for parts on the body (axle, hubs)
    shape: str = "box"       # "box" or "cylinder" (axis along x)


def _box(center, half, material, block, frame) -> Part:
    return Part(frame @ M.translate(*center), tuple(half), material, block)


def root_matrix(pose: Pose) -> np.ndarray:
    return (M.translate(pose.x, pose.y, pose.z) @ M.rot_y(pose.yaw)
            @ M.rot_x(pose.pitch) @ M.rot_z(pose.roll))


def block_frame(pose: Pose, i: int, root: np.ndarray | None = None) -> np.ndarray:
    """Axle-centred frame of slab *i*: y along the slab, z out of its front."""
    root = root_matrix(pose) if root is None else root
    # Rx(-hip): a positive (forward) swing moves the slab's lower end towards +z.
    return root @ M.translate(block_x(i), 0.0, 0.0) @ M.rot_x(-pose.hips[i]) @ M.translate(0.0, pose.slide[i], 0.0)


def foot_point(pose: Pose, i: int) -> np.ndarray:
    """World position of the bottom-centre of slab *i*."""
    bottom = -PIVOT_Y - pose.extend[i]
    return M.transform_point(block_frame(pose, i), (0.0, bottom, 0.0))


def build_parts(pose: Pose) -> list[Part]:
    root = root_matrix(pose)
    parts: list[Part] = []
    hw, hd = BLOCK_W / 2, DEPTH / 2
    for i in range(4):
        frame = block_frame(pose, i, root)
        lower = frame @ M.translate(0.0, -pose.extend[i], 0.0)
        # Upper section: axle to the top, with the screens.
        up_lo, up_hi = SPLIT + 0.002, UPPER_TOP
        parts.append(_box((0, (up_lo + up_hi) / 2, 0), (hw, (up_hi - up_lo) / 2, hd), BODY, i, frame))
        # Lower section (telescopes): seam to the foot pad.
        lo_lo, lo_hi = -PIVOT_Y + FOOT, SPLIT - 0.002
        # A sleeve hidden inside the upper section shows when the leg extends.
        parts.append(_box((0, (lo_lo + lo_hi) / 2, 0), (hw, (lo_hi - lo_lo) / 2, hd), BODY, i, lower))
        if pose.extend[i] > 0.004:
            sleeve = min(pose.extend[i], 0.12)
            parts.append(_box((0, SPLIT + 0.002 - sleeve / 2, 0), (hw - 0.006, sleeve / 2 + 0.002, hd - 0.012), TRIM, i, frame))
        parts.append(_box((0, -PIVOT_Y + FOOT / 2, 0), (hw - 0.002, FOOT / 2, hd - 0.004), RUBBER, i, lower))
        # Front and back display screens near the top.
        sy0, sy1 = 0.035, 0.150
        for sign in (1, -1):
            parts.append(_box((0, (sy0 + sy1) / 2, sign * (hd + 0.0012)), (hw - 0.011, (sy1 - sy0) / 2, 0.0012), SCREEN, i, frame))
        # Vent grille on the front of the lower section.
        parts.append(_box((0, -0.58, hd + 0.0010), (hw - 0.016, 0.075, 0.0012), GRILLE, i, lower))
        # Armour plate on the outward faces of the outer slabs.
        if i in OUTER:
            sx = -1 if i == 0 else 1
            parts.append(_box((sx * (hw + 0.0015), -0.06, 0), (0.0015, 0.20, hd - 0.03), TRIM, i, frame))
            parts.append(_box((sx * (hw + 0.0015), -0.53, 0), (0.0015, 0.17, hd - 0.03), TRIM, i, lower))
    # Axle through all four slabs and hub caps on the outside.
    span = 2 * abs(block_x(0)) + BLOCK_W
    parts.append(Part(root, (span / 2 + 0.004, 0.016, 0.016), CHROME, -1, "cylinder"))
    for sx in (-1, 1):
        cap = root @ M.translate(sx * (span / 2 + 0.006), 0.0, 0.0)
        parts.append(Part(cap, (0.004, 0.032, 0.032), CHROME, -1, "cylinder"))
    return parts


def lowest_point(pose: Pose) -> float:
    """Lowest world y of any slab corner, used to keep TARS on the floor."""
    root = root_matrix(pose)
    low = 1e9
    hw, hd = BLOCK_W / 2, DEPTH / 2
    for i in range(4):
        frame = block_frame(pose, i, root)
        for y in (UPPER_TOP, -PIVOT_Y - pose.extend[i]):
            for z in (-hd, hd):
                for x in (-hw, hw):
                    low = min(low, float(M.transform_point(frame, (x, y, z))[1]))
    return low
