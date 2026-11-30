"""TARS rig and animator: geometry, grounding, gait, wheel transform, states (no GL)."""
import math
import unittest

from tars.stage.animator import STEP_ANGLE, TarsAnimator
from tars.stage.rig import BLOCK_W, DEPTH, HEIGHT, PIVOT_Y, SCREEN, WHEEL_RADIUS, Pose, build_parts, foot_point, lowest_point


def run(animator: TarsAnimator, seconds: float, dt: float = 1 / 60):
    poses = []
    for _ in range(int(seconds / dt)):
        poses.append(animator.tick(dt))
    return poses


class RigTests(unittest.TestCase):
    def test_standing_proportions(self):
        pose = Pose()
        self.assertAlmostEqual(lowest_point(pose), 0.0, places=5)
        width = 4 * BLOCK_W + 3 * 0.008
        self.assertGreater(HEIGHT / width, 2.2)       # tall monolith
        self.assertLess(HEIGHT / width, 2.8)
        self.assertGreater(DEPTH, 2 * BLOCK_W)        # slabs deeper than wide

    def test_four_slabs_each_with_front_and_back_screens(self):
        screens = [p for p in build_parts(Pose()) if p.material == SCREEN]
        self.assertEqual(sorted(p.block for p in screens), [0, 0, 1, 1, 2, 2, 3, 3])

    def test_forward_swing_moves_the_foot_forward(self):
        pose = Pose()
        pose.hips[0] = 0.3
        self.assertGreater(foot_point(pose, 0)[2], 0.1)
        self.assertAlmostEqual(foot_point(pose, 1)[2], 0.0, places=5)

    def test_wheel_slide_centres_the_axle(self):
        pose = Pose(slide=[PIVOT_Y - WHEEL_RADIUS] * 4)
        self.assertAlmostEqual(PIVOT_Y - pose.slide[0], HEIGHT - PIVOT_Y + pose.slide[0], places=5)


class AnimatorTests(unittest.TestCase):
    def test_every_state_keeps_tars_on_the_floor(self):
        animator = TarsAnimator(seed=3)
        for state in TarsAnimator.STATES:
            animator.set_state(state)
            animator.set_voice_level(0.8)
            animator.set_mic_level(0.6)
            for pose in run(animator, 2.0):
                self.assertAlmostEqual(lowest_point(pose), 0.0, places=4, msg=state)
                self.assertTrue(all(abs(h) < 0.6 for h in pose.hips), state)

    def test_unknown_state_is_idle(self):
        animator = TarsAnimator()
        animator.set_state("dancing")
        self.assertEqual(animator.state, "idle")

    def test_arrival_walk_ends_at_centre_standing(self):
        animator = TarsAnimator(seed=1)
        animator.follow_camera = False
        animator.arrive(4)
        poses = run(animator, 5.0)
        self.assertFalse(animator.busy)
        last = poses[-1]
        self.assertAlmostEqual(last.z, 0.0, delta=0.02)
        # During the walk the swing pair really swings, and alternates.
        swings = [p.hips[0] - p.hips[1] for p in poses[:180]]
        self.assertGreater(max(swings), STEP_ANGLE * 1.5)
        self.assertLess(min(swings), -STEP_ANGLE * 1.5)
        for pose in poses:
            self.assertAlmostEqual(lowest_point(pose), 0.0, places=4)

    def test_walking_backwards_moves_away(self):
        animator = TarsAnimator(seed=1)
        animator.follow_camera = False
        animator.walk(-4)
        poses = run(animator, 4.0)
        self.assertLess(poses[-1].z, -0.3)

    def test_wheel_demo_transforms_rolls_and_returns(self):
        animator = TarsAnimator(seed=1)
        animator.follow_camera = False
        animator.roll_demo()
        poses = run(animator, 9.0)
        self.assertFalse(animator.busy)
        mid = max(poses, key=lambda p: abs(p.z))
        self.assertGreater(abs(mid.z), 0.5)                          # it rolled somewhere
        spokes = [p for p in poses if abs(p.slide[0] - (PIVOT_Y - WHEEL_RADIUS)) < 1e-6]
        self.assertTrue(spokes)
        fanned = max(spokes, key=lambda p: abs(p.hips[1] - p.hips[0]))
        self.assertAlmostEqual(abs(fanned.hips[1] - fanned.hips[0]), math.pi / 2, places=2)
        self.assertAlmostEqual(poses[-1].z, 0.0, delta=0.02)
        self.assertEqual(poses[-1].slide, [0.0] * 4)

    def test_turns_to_face_the_camera(self):
        animator = TarsAnimator(seed=1)
        animator.set_view_yaw(1.2)
        poses = run(animator, 4.0)
        self.assertAlmostEqual(poses[-1].yaw, 1.2, delta=0.2)

    def test_attention_flashes_and_decays(self):
        animator = TarsAnimator(seed=1)
        animator.attention()
        self.assertGreater(animator.tick(1 / 60).alert, 0.9)
        self.assertEqual(run(animator, 1.5)[-1].alert, 0.0)

    def test_gestures_move_stay_grounded_and_settle(self):
        for name in TarsAnimator.GESTURES:
            animator = TarsAnimator(seed=2)
            animator.follow_camera = False
            run(animator, 0.5)
            self.assertTrue(animator.gesture(name), name)
            poses = run(animator, TarsAnimator.GESTURES[name] + 1.5)
            movement = max(max(abs(s) for s in p.slide) + abs(p.roll) + max(abs(h) for h in p.hips) for p in poses)
            self.assertGreater(movement, 0.03, name)
            for pose in poses:
                self.assertAlmostEqual(lowest_point(pose), 0.0, places=4, msg=name)
            self.assertIsNone(animator.gesturing, name)
            self.assertLess(max(abs(s) for s in poses[-1].slide), 0.003, name)

    def test_gestures_wait_while_walking(self):
        animator = TarsAnimator(seed=1)
        animator.walk(4)
        animator.tick(1 / 60)
        self.assertFalse(animator.gesture("bow"))
        self.assertFalse(animator.gesture("moonwalk"))

    def test_speaking_moves_with_the_voice(self):
        quiet, loud = TarsAnimator(seed=1), TarsAnimator(seed=1)
        for a, level in ((quiet, 0.0), (loud, 1.0)):
            a.set_state("speaking")
            a.set_voice_level(level)
        q = run(quiet, 2.0)
        lo = run(loud, 2.0)
        spread = lambda poses: max(abs(p.hips[1] - p.hips[2]) for p in poses)  # noqa: E731
        self.assertGreater(spread(lo), spread(q) + 0.03)


if __name__ == "__main__":
    unittest.main()
