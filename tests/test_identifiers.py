import unittest

from identifiers import normalize_registration_number


class RegistrationNumberTests(unittest.TestCase):
    def test_accepts_and_normalizes_valid_registration_numbers(self):
        for value in ("SYN-000123", " \tsyn-000123\n"):
            with self.subTest(value=value):
                self.assertEqual(normalize_registration_number(value), "SYN-000123")

    def test_non_strings_raise_type_error(self):
        with self.assertRaises(TypeError):
            normalize_registration_number(123)

    def test_invalid_string_formats_raise_value_error(self):
        for value in ("SYN-12345", "SYN-1234567", "XYZ-000123", "SYN-１２３４５６"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_registration_number(value)
