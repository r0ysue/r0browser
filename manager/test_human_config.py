"""Timing and geometry configuration of the humanized input layer."""

import random
import sys
import time
import unittest
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r0browser.human.config import (  # noqa: E402
    HumanConfig,
    merge_config,
    rand,
    rand_int,
    rand_int_range,
    rand_log,
    rand_lognormal,
    rand_range,
    resolve_config,
    sleep_ms,
)

SAMPLES = 400


class PresetTests(unittest.TestCase):
    """The two presets, the override merging and the removed settings."""

    def test_the_default_preset_is_the_dataclass_itself(self):
        self.assertEqual(HumanConfig(), resolve_config('default'))

    def test_the_careful_preset_is_slower_than_the_default_one(self):
        default = resolve_config('default')
        careful = resolve_config('careful')
        self.assertGreater(careful.typing_delay, default.typing_delay)
        self.assertGreater(careful.typing_delay_spread, default.typing_delay_spread)
        self.assertGreater(careful.mouse_time_base, default.mouse_time_base)
        self.assertGreater(careful.mouse_time_per_bit, default.mouse_time_per_bit)
        self.assertGreater(careful.key_hold[1], default.key_hold[1])
        self.assertGreater(careful.field_switch_delay[1], default.field_switch_delay[1])
        self.assertGreater(careful.scroll_settle_delay[1], default.scroll_settle_delay[1])

    def test_the_careful_preset_idles_between_actions(self):
        self.assertFalse(resolve_config('default').idle_between_actions)
        careful = resolve_config('careful')
        self.assertTrue(careful.idle_between_actions)
        self.assertEqual((0.4, 1.0), careful.idle_between_duration)

    def test_an_unknown_preset_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            resolve_config('turbo')
        self.assertIn('turbo', str(caught.exception))
        self.assertIn('careful, default', str(caught.exception))

    def test_an_override_wins_over_the_preset(self):
        cfg = resolve_config('careful', {'typing_delay': 42, 'mouse_time_spread': 0.0})
        self.assertEqual(42, cfg.typing_delay)
        self.assertEqual(0.0, cfg.mouse_time_spread)
        # every other field still comes from the preset
        self.assertEqual(220, cfg.mouse_time_base)
        self.assertEqual((70, 190), cfg.key_hold)

    def test_a_preset_is_never_mutated_by_an_override(self):
        before = resolve_config('careful')
        resolve_config('careful', {'typing_delay': 1})
        self.assertEqual(before, resolve_config('careful'))

    def test_a_removed_setting_is_dropped_with_a_warning(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            cfg = resolve_config('default', {'mouse_burst_size': 5, 'typing_delay': 77})
        self.assertEqual(77, cfg.typing_delay)
        self.assertFalse(hasattr(cfg, 'mouse_burst_size'))
        self.assertEqual(1, len(caught))
        self.assertTrue(issubclass(caught[0].category, FutureWarning))
        self.assertIn('mouse_burst_size', str(caught[0].message))

    def test_every_removed_setting_is_known(self):
        for key in (
            'mouse_steps_divisor',
            'mouse_burst_size',
            'mouse_burst_pause',
            'scroll_delta_base',
            'scroll_delta_variance',
        ):
            with self.subTest(key=key):
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter('always')
                    cfg = resolve_config('default', {key: 1})
                self.assertEqual(HumanConfig(), cfg)
                self.assertEqual(1, len(caught))

    def test_a_config_without_removed_settings_warns_about_nothing(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            resolve_config('default', {'typing_delay': 10})
        self.assertEqual([], caught)

    def test_merge_config_returns_a_new_config_and_keeps_the_base(self):
        base = resolve_config('default')
        merged = merge_config(base, {'typing_delay': 5, 'key_hold': (1, 2)})
        self.assertEqual(5, merged.typing_delay)
        self.assertEqual((1, 2), merged.key_hold)
        self.assertIsNot(merged, base)
        self.assertEqual(HumanConfig(), base)

    def test_merge_config_ignores_unknown_keys(self):
        merged = merge_config(HumanConfig(), {'not_a_setting': 1, 'typing_delay': 9})
        self.assertEqual(9, merged.typing_delay)

    def test_merge_config_without_overrides_returns_the_base(self):
        base = HumanConfig()
        self.assertIs(base, merge_config(base, None))
        self.assertIs(base, merge_config(base, {}))


class RandomHelperTests(unittest.TestCase):
    """Every helper stays inside the bounds its docstring promises."""

    def setUp(self):
        random.seed(20261111)

    def test_rand_stays_inside_its_bounds(self):
        for _ in range(SAMPLES):
            self.assertGreaterEqual(rand(-3.5, 7.25), -3.5)
            self.assertLessEqual(rand(-3.5, 7.25), 7.25)

    def test_rand_int_reaches_both_ends(self):
        seen = {rand_int(1, 3) for _ in range(SAMPLES)}
        self.assertEqual({1, 2, 3}, seen)

    def test_rand_range_reads_a_tuple(self):
        for _ in range(SAMPLES):
            value = rand_range((60, 175))
            self.assertGreaterEqual(value, 60)
            self.assertLessEqual(value, 175)

    def test_rand_int_range_reaches_both_ends(self):
        seen = {rand_int_range((2.0, 4.0)) for _ in range(SAMPLES)}
        self.assertEqual({2, 3, 4}, seen)

    def test_rand_log_is_clipped_to_the_percentile_window(self):
        seen = set()
        for _ in range(SAMPLES):
            value = rand_log((60, 175))
            self.assertGreaterEqual(value, 30)
            self.assertLessEqual(value, 350)
            seen.add(value)
        self.assertGreater(len(seen), 10)

    def test_rand_log_falls_back_to_uniform_for_a_non_positive_bound(self):
        for _ in range(SAMPLES):
            value = rand_log((-60, 30))
            self.assertGreaterEqual(value, -60)
            self.assertLessEqual(value, 30)

    def test_rand_log_of_a_degenerate_range_is_the_bound(self):
        self.assertEqual(90.0, rand_log((90, 90)))

    def test_rand_log_accepts_swapped_bounds(self):
        for _ in range(SAMPLES):
            value = rand_log((175, 60))
            self.assertGreaterEqual(value, 30)
            self.assertLessEqual(value, 350)

    def test_rand_lognormal_without_a_positive_median_is_zero(self):
        self.assertEqual(0.0, rand_lognormal(0, 0.3))
        self.assertEqual(0.0, rand_lognormal(-10, 0.3))

    def test_rand_lognormal_without_a_spread_is_the_median(self):
        self.assertEqual(150.0, rand_lognormal(150, 0))
        self.assertEqual(150.0, rand_lognormal(150, -1))

    def test_rand_lognormal_is_right_skewed_around_its_median(self):
        values = sorted(rand_lognormal(150, 0.3) for _ in range(4000))
        self.assertGreater(values[0], 0)
        median = values[len(values) // 2]
        self.assertGreater(median, 75)
        self.assertLess(median, 300)
        # the mean of a log-normal sits above its median
        self.assertGreater(sum(values) / len(values), median)

    def test_sleep_ms_ignores_a_non_positive_duration(self):
        started = time.monotonic()
        sleep_ms(0)
        sleep_ms(-25)
        self.assertLess(time.monotonic() - started, 0.5)

    def test_sleep_ms_waits(self):
        # Windows wakes a sleeping thread on a ~15.6 ms tick, so a short sleep
        # can come back up to one tick early; the floor leaves room for that.
        started = time.monotonic()
        sleep_ms(60)
        self.assertGreaterEqual(time.monotonic() - started, 0.04)


if __name__ == '__main__':
    unittest.main()
