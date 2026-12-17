"""The Bezier / minimum-jerk stroke planner of the humanized input layer."""

import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r0browser.human import mouse  # noqa: E402
from r0browser.human.config import HumanConfig  # noqa: E402
from r0browser.human.mouse import (  # noqa: E402
    FRAME_MS,
    Point,
    click_target,
    human_click,
    human_idle,
    human_move,
    plan_move,
    plan_stroke,
    stroke_duration,
)

# Two events per stroke and no spread: a stroke lasts two display frames, so
# the tests that really move a fake mouse stay fast and deterministic.
FAST = HumanConfig(
    mouse_time_base=0.0,
    mouse_time_per_bit=0.0,
    mouse_time_spread=0.0,
    mouse_min_steps=2,
    mouse_max_steps=2,
    mouse_wobble_max=0.0,
    mouse_overshoot_chance=0.0,
)


class FakeMouse:
    """The four calls of the RawMouse protocol, recorded in order."""

    def __init__(self):
        self.events = []

    def move(self, x, y):
        self.events.append(('move', x, y))

    def down(self):
        self.events.append(('down',))

    def up(self):
        self.events.append(('up',))

    def wheel(self, delta_x, delta_y):
        self.events.append(('wheel', delta_x, delta_y))


class GeometryTests(unittest.TestCase):
    """The invariants of the curve the pointer follows."""

    def test_a_bezier_starts_and_ends_on_its_endpoints(self):
        p0, p1, p2, p3 = Point(10, 20), Point(40, -5), Point(80, 90), Point(300, 200)
        start = mouse._bezier(p0, p1, p2, p3, 0.0)
        end = mouse._bezier(p0, p1, p2, p3, 1.0)
        self.assertEqual((10, 20), (start.x, start.y))
        self.assertEqual((300, 200), (end.x, end.y))

    def test_a_bezier_passes_through_its_middle(self):
        p0, p1, p2, p3 = Point(0, 0), Point(0, 0), Point(100, 100), Point(100, 100)
        middle = mouse._bezier(p0, p1, p2, p3, 0.5)
        self.assertAlmostEqual(50, middle.x, places=6)
        self.assertAlmostEqual(50, middle.y, places=6)

    def test_the_progress_curve_runs_from_zero_to_one(self):
        for peak in (0.22, 0.3, 0.38):
            with self.subTest(peak=peak):
                curve = mouse._progress_curve(peak)
                self.assertAlmostEqual(0.0, curve(0.0), places=9)
                self.assertAlmostEqual(1.0, curve(1.0), places=9)

    def test_the_progress_curve_never_goes_backwards(self):
        for peak in (0.22, 0.3, 0.38):
            with self.subTest(peak=peak):
                curve = mouse._progress_curve(peak)
                previous = -1.0
                for step in range(0, 101):
                    value = curve(step / 100)
                    self.assertGreaterEqual(value, previous - 1e-12)
                    previous = value

    def test_the_speed_peaks_where_the_peak_says(self):
        # the time warp puts half of the distance at ``peak`` of the time
        for peak in (0.22, 0.3, 0.38):
            with self.subTest(peak=peak):
                self.assertAlmostEqual(0.5, mouse._progress_curve(peak)(peak), places=6)

    def test_the_easing_runs_from_zero_to_one(self):
        self.assertEqual(0.0, mouse._ease_in_out(0.0))
        self.assertEqual(1.0, mouse._ease_in_out(1.0))
        self.assertAlmostEqual(0.5, mouse._ease_in_out(0.5), places=9)

    def test_the_control_points_stay_around_the_stroke(self):
        random.seed(7)
        start, end = Point(0, 0), Point(400, 0)
        for _ in range(50):
            cp1, cp2 = mouse._random_control_points(start, end, 0.12)
            self.assertGreater(cp1.x, -100)
            self.assertLess(cp2.x, 500)
            self.assertLess(abs(cp1.y), 60)
            self.assertLess(abs(cp2.y), 60)

    def test_a_point_has_no_dict(self):
        point = Point(1, 2)
        self.assertEqual((1, 2), (point.x, point.y))
        with self.assertRaises(AttributeError):
            point.z = 3


class DurationTests(unittest.TestCase):
    """Fitts' law: a longer move takes longer."""

    def test_the_duration_grows_with_the_distance(self):
        cfg = HumanConfig(mouse_time_spread=0.0)
        distances = [8, 64, 256, 1024, 4096]
        durations = [stroke_duration(d, cfg) for d in distances]
        for shorter, longer in zip(durations, durations[1:]):
            self.assertLess(shorter, longer)

    def test_the_duration_follows_the_formula_without_spread(self):
        cfg = HumanConfig(mouse_time_spread=0.0, mouse_time_base=160, mouse_time_per_bit=75)
        expected = 160 + 75 * math.log2(1 + 512 / 8)
        self.assertAlmostEqual(expected, stroke_duration(512, cfg), places=6)

    def test_the_duration_never_drops_below_two_frames(self):
        cfg = HumanConfig(mouse_time_base=0.0, mouse_time_per_bit=0.0, mouse_time_spread=0.0)
        self.assertEqual(FRAME_MS * 2, stroke_duration(1000, cfg))

    def test_the_duration_spreads_around_its_median(self):
        random.seed(11)
        cfg = HumanConfig()
        near = [stroke_duration(60, cfg) for _ in range(300)]
        far = [stroke_duration(900, cfg) for _ in range(300)]
        self.assertGreater(len(set(near)), 100)
        self.assertGreater(sum(far) / len(far), sum(near) / len(near))


class StrokeTests(unittest.TestCase):
    """One stroke and one whole move."""

    def setUp(self):
        random.seed(4242)

    def test_a_stroke_lands_exactly_on_its_target(self):
        for _ in range(50):
            points = plan_stroke(10, 20, 640, 480, HumanConfig())
            self.assertTrue(points)
            self.assertEqual((640, 480), points[-1][:2])

    def test_every_step_of_a_stroke_moves_and_waits(self):
        points = plan_stroke(0, 0, 800, 600, HumanConfig())
        previous = (0, 0)
        for x, y, dt in points:
            self.assertTrue(abs(x - previous[0]) >= 1 or abs(y - previous[1]) >= 1)
            self.assertGreaterEqual(dt, 0)
            previous = (x, y)

    def test_a_stroke_never_reports_more_than_its_bounds(self):
        cfg = HumanConfig(mouse_min_steps=3, mouse_max_steps=5)
        for _ in range(30):
            points = plan_stroke(0, 0, 900, 700, cfg)
            self.assertLessEqual(len(points), 5)

    def test_a_sub_pixel_move_reports_nothing(self):
        self.assertEqual([], plan_stroke(10, 10, 10.2, 10.1, HumanConfig()))
        self.assertEqual([], plan_move(10, 10, 10.2, 10.1, HumanConfig()))

    def test_a_stroke_of_a_given_duration_fits_in_it(self):
        points = plan_stroke(0, 0, 400, 0, HumanConfig(), duration=100)
        self.assertLessEqual(sum(dt for _, _, dt in points), 100 + 1e-6)

    def test_a_move_lands_exactly_on_its_target(self):
        for _ in range(50):
            points = plan_move(0, 0, 700, 300, HumanConfig())
            self.assertTrue(points)
            self.assertEqual((700, 300), points[-1][:2])

    def test_a_move_without_overshoot_is_one_stroke(self):
        points = plan_move(0, 0, 300, 300, FAST)
        self.assertTrue(points)
        self.assertLessEqual(len(points), 2)
        self.assertEqual((300, 300), points[-1][:2])

    def test_a_move_that_overshoots_corrects_itself(self):
        cfg = HumanConfig(
            mouse_time_base=0.0,
            mouse_time_per_bit=0.0,
            mouse_time_spread=0.0,
            mouse_min_steps=2,
            mouse_max_steps=2,
            mouse_overshoot_chance=1.0,
        )
        random.seed(3)
        points = plan_move(0, 0, 600, 0, cfg)
        self.assertGreater(len(points), 2)
        self.assertEqual((600, 0), points[-1][:2])
        # the main stroke lands somewhere else, the correction brings it home
        middle = points[1]
        self.assertNotEqual((600, 0), middle[:2])


class ActionTests(unittest.TestCase):
    """The helpers that drive a real mouse."""

    def setUp(self):
        random.seed(99)

    def test_a_click_target_is_inside_the_box(self):
        box = {'x': 100, 'y': 50, 'width': 200, 'height': 40}
        cfg = HumanConfig()
        for is_input in (True, False):
            for _ in range(100):
                point = click_target(box, is_input, cfg)
                self.assertGreaterEqual(point.x, 100)
                self.assertLessEqual(point.x, 300)
                self.assertGreaterEqual(point.y, 50)
                self.assertLessEqual(point.y, 90)

    def test_a_click_target_of_an_input_sits_towards_its_left(self):
        box = {'x': 0, 'y': 0, 'width': 400, 'height': 40}
        cfg = HumanConfig()
        xs = [click_target(box, True, cfg).x for _ in range(200)]
        self.assertLess(max(xs), 400 * 0.31)

    def test_a_move_ends_on_the_target(self):
        raw = FakeMouse()
        human_move(raw, 0, 0, 320, 240, FAST)
        self.assertEqual(('move', 320, 240), raw.events[-1])
        self.assertTrue(all(event[0] == 'move' for event in raw.events))

    def test_a_click_presses_and_releases_once(self):
        raw = FakeMouse()
        human_click(raw, True, FAST)
        self.assertEqual([('down',), ('up',)], raw.events)

    def test_an_idle_pointer_drifts(self):
        raw = FakeMouse()
        cfg = HumanConfig(idle_drift_px=2, idle_pause_range=(1, 2))
        human_idle(raw, 0.05, 100, 100, cfg)
        self.assertTrue(raw.events)
        for event in raw.events:
            self.assertEqual('move', event[0])
            self.assertIsInstance(event[1], int)
            self.assertIsInstance(event[2], int)


if __name__ == '__main__':
    unittest.main()
