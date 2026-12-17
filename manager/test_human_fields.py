"""Field classification of the humanized text input."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r0browser.human.fields import (  # noqa: E402
    NOT_FILLABLE,
    SET,
    TYPE,
    FieldKindError,
    allows_mistype,
    classify,
    datetime_parts,
    normalize_set_value,
    not_fillable_message,
    segment_auto_advances,
    use_24h,
    validate_number,
)


class ClassifyTests(unittest.TestCase):
    """The same targets Playwright's fill accepts and rejects."""

    def test_text_like_inputs_are_typed_into(self):
        for kind in ('', 'email', 'number', 'password', 'search', 'tel', 'text', 'url'):
            with self.subTest(kind=kind):
                self.assertEqual(TYPE, classify('input', kind, False))

    def test_value_inputs_are_set(self):
        for kind in ('color', 'date', 'time', 'datetime-local', 'month', 'range', 'week'):
            with self.subTest(kind=kind):
                self.assertEqual(SET, classify('input', kind, False))

    def test_every_other_input_is_refused(self):
        for kind in ('checkbox', 'file', 'hidden', 'radio', 'submit', 'button', 'image'):
            with self.subTest(kind=kind):
                self.assertEqual(NOT_FILLABLE, classify('input', kind, False))

    def test_a_textarea_and_a_contenteditable_are_typed_into(self):
        self.assertEqual(TYPE, classify('textarea', None, False))
        self.assertEqual(TYPE, classify('div', None, True))

    def test_another_element_is_refused(self):
        self.assertEqual(NOT_FILLABLE, classify('div', None, False))
        self.assertEqual(NOT_FILLABLE, classify('select', None, False))
        self.assertEqual(NOT_FILLABLE, classify('', None, False))

    def test_the_tag_and_the_type_are_case_insensitive(self):
        self.assertEqual(TYPE, classify('INPUT', 'TEXT', False))
        self.assertEqual(SET, classify('Input', 'Date', False))
        self.assertEqual(TYPE, classify('TextArea', None, False))

    def test_an_input_without_a_type_is_typed_into(self):
        self.assertEqual(TYPE, classify('input', None, False))


class MistypeTests(unittest.TestCase):
    """Typos are simulated only where a human makes and corrects them safely."""

    def test_number_email_password_tel_and_url_never_mistype(self):
        for kind in ('number', 'email', 'password', 'tel', 'url'):
            with self.subTest(kind=kind):
                self.assertFalse(allows_mistype('input', kind))

    def test_other_inputs_mistype(self):
        for kind in ('', 'text', 'search'):
            with self.subTest(kind=kind):
                self.assertTrue(allows_mistype('input', kind))

    def test_a_textarea_and_a_contenteditable_mistype(self):
        self.assertTrue(allows_mistype('textarea', None))
        self.assertTrue(allows_mistype('div', None))


class SetValueTests(unittest.TestCase):
    """Playwright's normalization and rejection rules for value inputs."""

    def test_a_color_value_is_trimmed_and_lowercased(self):
        self.assertEqual('#ff0000', normalize_set_value('color', '  #FF0000 '))

    def test_another_value_is_only_trimmed(self):
        self.assertEqual('#FF0000', normalize_set_value('date', ' #FF0000 '))
        self.assertEqual('2026-01-02', normalize_set_value('date', '2026-01-02'))

    def test_a_number_accepts_numbers_and_the_empty_value(self):
        self.assertEqual('12', validate_number(' 12 '))
        self.assertEqual('-1.5', validate_number('-1.5'))
        self.assertEqual('', validate_number(''))

    def test_a_number_refuses_text(self):
        with self.assertRaises(FieldKindError):
            validate_number('abc')

    def test_the_message_of_a_refused_input_names_its_type(self):
        self.assertEqual(
            'Input of type "checkbox" cannot be filled',
            not_fillable_message('input', 'CheckBox'),
        )

    def test_the_message_of_another_element_is_generic(self):
        self.assertEqual(
            'Element is not an <input>, <textarea> or [contenteditable] element',
            not_fillable_message('div', None),
        )


class DateTimeEditorTests(unittest.TestCase):
    """The keystrokes per segment of a native date/time editor."""

    def test_a_date_splits_into_year_month_and_day(self):
        self.assertEqual(
            {'year': '2026', 'month': '01', 'day': '02'},
            datetime_parts('date', '2026-01-02'),
        )

    def test_a_month_splits_into_year_and_month(self):
        self.assertEqual({'year': '2026', 'month': '12'}, datetime_parts('month', '2026-12'))

    def test_a_week_splits_into_year_and_week(self):
        self.assertEqual({'year': '2026', 'week': '07'}, datetime_parts('week', '2026-W07'))

    def test_a_time_splits_into_hour_and_minute(self):
        parts = datetime_parts('time', '13:45')
        self.assertEqual('45', parts['minute'])
        self.assertEqual(13, parts['hour24'])
        self.assertEqual('01', parts['hour12'])
        self.assertEqual('01', parts['hour'])

    def test_a_time_keeps_seconds_and_pads_the_milliseconds(self):
        parts = datetime_parts('time', '00:30:59.5')
        self.assertEqual('59', parts['second'])
        self.assertEqual('500', parts['millisecond'])
        self.assertEqual('12', parts['hour12'])

    def test_a_datetime_local_splits_both_halves(self):
        parts = datetime_parts('datetime-local', '2026-01-02T23:59')
        self.assertEqual('2026', parts['year'])
        self.assertEqual('02', parts['day'])
        self.assertEqual(23, parts['hour24'])
        self.assertEqual('11', parts['hour12'])

    def test_a_malformed_value_splits_into_nothing(self):
        self.assertIsNone(datetime_parts('date', '2026-1-2'))
        self.assertIsNone(datetime_parts('date', 'not a date'))
        self.assertIsNone(datetime_parts('range', '5'))

    def test_the_hour_follows_the_editor_that_has_no_ampm(self):
        parts = datetime_parts('time', '13:45')
        self.assertEqual('13', use_24h(parts, False)['hour'])
        self.assertEqual('01', use_24h(parts, True)['hour'])

    def test_use_24h_never_mutates_the_parts_it_gets(self):
        parts = datetime_parts('time', '13:45')
        use_24h(parts, False)
        self.assertEqual('01', parts['hour'])

    def test_two_digit_segments_advance_by_themselves(self):
        parts = datetime_parts('date', '2026-01-02')
        self.assertTrue(segment_auto_advances('day', parts, 'date'))
        self.assertTrue(segment_auto_advances('month', parts, 'date'))
        self.assertTrue(segment_auto_advances('minute', {'minute': '45'}, 'time'))

    def test_the_year_never_advances_by_itself(self):
        self.assertFalse(segment_auto_advances('year', {'year': '2026'}, 'date'))

    def test_a_short_segment_does_not_advance(self):
        self.assertFalse(segment_auto_advances('day', {'day': '2'}, 'date'))
        self.assertFalse(segment_auto_advances('millisecond', {'millisecond': '50'}, 'time'))

    def test_the_month_of_a_month_input_is_a_name_and_never_advances(self):
        parts = datetime_parts('month', '2026-01')
        self.assertFalse(segment_auto_advances('month', parts, 'month'))
        self.assertTrue(segment_auto_advances('month', parts, 'date'))


if __name__ == '__main__':
    unittest.main()
