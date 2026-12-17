"""The keyboard model of the humanized input layer."""

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r0browser.human import keyboard  # noqa: E402
from r0browser.human.config import HumanConfig  # noqa: E402
from r0browser.human.keyboard import (  # noqa: E402
    NEARBY_KEYS,
    SHIFT_SYMBOLS,
    gap_factor,
    human_type,
    key_gap,
    key_hold,
    physical_key,
)

# Every delay of one or two milliseconds: the timing model is exercised, the
# tests do not wait for it.
FAST = HumanConfig(
    typing_delay=1.0,
    typing_delay_spread=0.0,
    typing_pause_chance=0.0,
    shift_down_delay=(1.0, 1.0),
    shift_up_delay=(0.0, 0.0),
    key_hold=(1.0, 1.0),
    mistype_chance=0.0,
    mistype_delay_notice=(1.0, 1.0),
    mistype_delay_correct=(1.0, 1.0),
)


class FakeKeyboard:
    """The four calls of the RawKeyboard protocol, recorded in order."""

    def __init__(self):
        self.events = []

    def down(self, key):
        self.events.append(('down', key))

    def up(self, key):
        self.events.append(('up', key))

    def type(self, text):
        self.events.append(('type', text))

    def insert_text(self, text):
        self.events.append(('insert', text))


class FakeCdp:
    def __init__(self):
        self.sent = []

    def send(self, method, params):
        self.sent.append((method, params))


class FakePage:
    def __init__(self):
        self.evaluated = []

    def evaluate(self, expression, argument):
        self.evaluated.append((expression, argument))


class KeyMappingTests(unittest.TestCase):
    """Physical keys, shift symbols and the keys next to each other."""

    def test_a_letter_and_its_capital_are_one_key(self):
        self.assertEqual('x', physical_key('x'))
        self.assertEqual('x', physical_key('X'))

    def test_a_digit_and_its_shift_symbol_are_one_key(self):
        self.assertEqual('Digit1', physical_key('1'))
        self.assertEqual('Digit1', physical_key('!'))
        self.assertEqual('Digit0', physical_key(')'))
        self.assertEqual('Minus', physical_key('-'))
        self.assertEqual('Minus', physical_key('_'))
        self.assertEqual('Quote', physical_key("'"))
        self.assertEqual('Quote', physical_key('"'))

    def test_every_shift_symbol_knows_its_key_and_its_virtual_code(self):
        for symbol in SHIFT_SYMBOLS:
            with self.subTest(symbol=symbol):
                self.assertIn(symbol, keyboard._SHIFT_SYMBOL_CODES)
                self.assertIn(symbol, keyboard._SHIFT_SYMBOL_KEYCODES)
                self.assertTrue(keyboard._SHIFT_SYMBOL_CODES[symbol])

    def test_a_mistype_of_a_letter_is_a_neighbouring_letter(self):
        random.seed(5)
        for letter in 'abcdefghijklmnopqrstuvwxyz':
            with self.subTest(letter=letter):
                wrong = keyboard._get_nearby_key(letter)
                self.assertIn(wrong, NEARBY_KEYS[letter])
                self.assertNotEqual(letter, wrong)

    def test_a_mistype_keeps_the_case_of_the_letter(self):
        random.seed(6)
        for _ in range(50):
            wrong = keyboard._get_nearby_key('A')
            self.assertTrue(wrong.isupper())
            self.assertIn(wrong.lower(), NEARBY_KEYS['a'])

    def test_a_mistype_of_a_digit_stays_a_digit(self):
        random.seed(7)
        for digit in '0123456789':
            with self.subTest(digit=digit):
                wrong = keyboard._get_nearby_key(digit)
                self.assertTrue(wrong.isdigit())
                self.assertIn(wrong, NEARBY_KEYS[digit])

    def test_a_character_without_neighbours_is_its_own_mistype(self):
        self.assertEqual('@', keyboard._get_nearby_key('@'))
        self.assertEqual(' ', keyboard._get_nearby_key(' '))

    def test_the_neighbour_table_never_points_at_itself(self):
        for key, neighbours in NEARBY_KEYS.items():
            with self.subTest(key=key):
                self.assertNotIn(key, neighbours)


class TimingTests(unittest.TestCase):
    """The hand model and the gaps between two presses."""

    def test_the_first_character_of_a_field_is_average(self):
        self.assertEqual(1.0, gap_factor('', 'a'))

    def test_a_word_start_is_the_slowest(self):
        self.assertEqual(1.3, gap_factor(' ', 'a'))

    def test_a_space_follows_fast(self):
        self.assertEqual(0.9, gap_factor('a', ' '))

    def test_the_same_letter_is_slower(self):
        self.assertEqual(1.05, gap_factor('a', 'A'))

    def test_the_other_hand_is_faster_than_the_same_hand(self):
        self.assertEqual(0.85, gap_factor('a', 'j'))  # left then right
        self.assertEqual(1.1, gap_factor('a', 's'))  # both left

    def test_a_character_without_a_hand_is_average(self):
        self.assertEqual(1.0, gap_factor('a', 'é'))
        self.assertEqual(1.0, gap_factor('é', 'a'))

    def test_a_gap_follows_the_median_without_spread(self):
        cfg = HumanConfig(typing_delay=150, typing_delay_spread=0.0, typing_pause_chance=0.0)
        self.assertAlmostEqual(150 * 0.85, key_gap(cfg, 'a', 'j'), places=6)
        self.assertAlmostEqual(150 * 1.3, key_gap(cfg, ' ', 'a'), places=6)

    def test_a_gap_never_drops_below_fifteen_milliseconds(self):
        cfg = HumanConfig(typing_delay=1.0, typing_delay_spread=0.0, typing_pause_chance=0.0)
        for _ in range(50):
            self.assertGreaterEqual(key_gap(cfg, 'a', 'b'), 15.0)

    def test_a_thinking_pause_can_lengthen_a_gap(self):
        random.seed(21)
        cfg = HumanConfig(typing_delay=150, typing_delay_spread=0.0, typing_pause_chance=1.0)
        self.assertGreaterEqual(key_gap(cfg, ' ', 'a'), 150 * 1.3 + 300)

    def test_a_key_is_held_inside_its_window(self):
        random.seed(22)
        cfg = HumanConfig(key_hold=(60, 175))
        for _ in range(200):
            hold = key_hold(cfg)
            self.assertGreaterEqual(hold, 30)
            self.assertLessEqual(hold, 350)
            self.assertGreaterEqual(hold, 1.0)


class TypingTests(unittest.TestCase):
    """What reaches the page for each kind of character."""

    def test_a_lower_case_letter_is_pressed_and_released(self):
        raw = FakeKeyboard()
        human_type(FakePage(), raw, 'ab', FAST)
        self.assertEqual(
            [('down', 'a'), ('up', 'a'), ('down', 'b'), ('up', 'b')],
            raw.events,
        )

    def test_a_capital_letter_is_typed_with_shift(self):
        raw = FakeKeyboard()
        human_type(FakePage(), raw, 'A', FAST)
        self.assertEqual(
            [('down', 'Shift'), ('down', 'A'), ('up', 'A'), ('up', 'Shift')],
            raw.events,
        )

    def test_a_non_ascii_character_is_inserted(self):
        raw = FakeKeyboard()
        page = FakePage()
        human_type(page, raw, 'é', FAST)
        self.assertEqual([('insert', 'é')], raw.events)
        self.assertEqual([], page.evaluated)

    def test_a_shift_symbol_goes_through_cdp_when_a_session_is_given(self):
        raw = FakeKeyboard()
        cdp = FakeCdp()
        page = FakePage()
        human_type(page, raw, '@', FAST, cdp_session=cdp)
        self.assertEqual([('down', 'Shift'), ('up', 'Shift')], raw.events)
        self.assertEqual([], page.evaluated)
        self.assertEqual(2, len(cdp.sent))
        method, params = cdp.sent[0]
        self.assertEqual('Input.dispatchKeyEvent', method)
        self.assertEqual('keyDown', params['type'])
        self.assertEqual(8, params['modifiers'])
        self.assertEqual('@', params['key'])
        self.assertEqual('Digit2', params['code'])
        self.assertEqual(50, params['windowsVirtualKeyCode'])
        self.assertEqual('@', params['text'])
        self.assertEqual('keyUp', cdp.sent[1][1]['type'])

    def test_a_shift_symbol_falls_back_to_the_page_without_a_session(self):
        raw = FakeKeyboard()
        page = FakePage()
        human_type(page, raw, '@', FAST)
        self.assertEqual(
            [('down', 'Shift'), ('insert', '@'), ('up', 'Shift')],
            raw.events,
        )
        self.assertEqual(1, len(page.evaluated))
        self.assertEqual('@', page.evaluated[0][1])

    def test_a_mistype_is_noticed_and_corrected(self):
        random.seed(31)
        cfg = HumanConfig(
            typing_delay=1.0,
            typing_delay_spread=0.0,
            typing_pause_chance=0.0,
            key_hold=(1.0, 1.0),
            mistype_chance=1.0,
            mistype_delay_notice=(1.0, 1.0),
            mistype_delay_correct=(1.0, 1.0),
        )
        raw = FakeKeyboard()
        human_type(FakePage(), raw, 'a', cfg)
        self.assertEqual(
            ['down', 'up', 'down', 'up', 'down', 'up'],
            [event for event, _ in raw.events],
        )
        wrong = raw.events[0][1]
        self.assertIn(wrong, NEARBY_KEYS['a'])
        self.assertEqual(('down', 'Backspace'), raw.events[2])
        self.assertEqual(('up', 'Backspace'), raw.events[3])
        self.assertEqual(('down', 'a'), raw.events[4])
        self.assertEqual(('up', 'a'), raw.events[5])

    def test_a_mistype_never_happens_without_the_chance(self):
        raw = FakeKeyboard()
        human_type(FakePage(), raw, 'hello', FAST)
        self.assertNotIn('Backspace', [key for _, key in raw.events])

    def test_a_space_is_typed_like_a_letter(self):
        raw = FakeKeyboard()
        human_type(FakePage(), raw, ' ', FAST)
        self.assertEqual([('down', ' '), ('up', ' ')], raw.events)


if __name__ == '__main__':
    unittest.main()
