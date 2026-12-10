"""Tests for the unit converter.

Run:  python -m unittest test_units -v
"""

import unittest

from model.skills import skill_answer
from model.units import conversion_request, unit_answer


class UnitAnswerTests(unittest.TestCase):
    def test_conversions(self):
        cases = {
            "5 km to miles": "5 km = 3.1069 miles",
            "convert 5 km to miles": "5 km = 3.1069 miles",
            "100 f to c": "100 °F = 37.7778 °C",
            "100°F to C": "100 °F = 37.7778 °C",
            "30 degrees celsius in fahrenheit": "30 °C = 86 °F",
            "-40 c to f": "-40 °C = -40 °F",
            "0 c to kelvin": "0 °C = 273.15 K",
            "how many cm in an inch": "1 in = 2.54 cm",
            "how many grams in a kg": "1 kg = 1,000 g",
            "how many feet in a mile?": "1 mile = 5,280 ft",
            "how many seconds in a day": "1 day = 86,400 s",
            "70 kg in pounds": "70 kg = 154.32 lb",
            "10 pounds in kg": "10 lb = 4.5359 kg",
            "1 gb in mb": "1 GB = 1,024 MB",
            "60 mph to km/h": "60 mph = 96.5606 km/h",
            "what is 2 liters in cups": "2 l = 8.4535 cups",
            "1 acre in square feet": "1 acre = 43,560 sq ft",
            "5 inches to cm": "5 in = 12.7 cm",
            "1,500 m to km": "1,500 m = 1.5 km",
            "What is 6 feet in meters?": "6 ft = 1.8288 m",
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(unit_answer(question), f"📏 **{expected}**")

    def test_not_unit_questions(self):
        for question in ["100 usd to inr", "10 pounds in rupees", "go to school", "time to go",
                         "what is python", "m to ft", "5 km to kg", "5 km to km", "how many people in india",
                         "what is 25*4", "in to the wild"]:
            with self.subTest(question=question):
                self.assertIsNone(conversion_request(question))

    def test_skills_route_units_and_keep_math(self):
        self.assertEqual(skill_answer("5 km to miles"), "📏 **5 km = 3.1069 miles**")
        self.assertEqual(skill_answer("what is 25*4"), "25*4 = 100")


class MathTests(unittest.TestCase):
    def test_sums(self):
        cases = {
            "12 plus 30": "12 + 30 = 42",
            "(3+5)*2": "(3+5)*2 = 16",
            "what is 10 divided by 4": "10 / 4 = 2.5",
            "2^10": "2 ** 10 = 1024",
            "calculate 7 x 6 please": "7 * 6 = 42",
            "what is 1000 + 2000?": "1000 + 2000 = 3000",
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(skill_answer(question), expected)

    def test_divide_by_zero(self):
        self.assertEqual(skill_answer("what is 5/0"), "You can't divide by zero.")

    def test_sentences_with_numbers_are_not_sums(self):
        for question in ["what happened in 1914-1918", "iphone 15 plus vs 14 pro", "12/5/2024",
                         "top 10 movies of 2023", "covid-19 symptoms", "windows 10 vs 11"]:
            with self.subTest(question=question):
                self.assertIsNone(skill_answer(question))

    def test_huge_or_deep_sums_are_refused_quickly(self):
        import time
        for question in ["(9^99)^99", "((((9^99)^99)^99)^99)", "1" + "+1" * 3000,
                         "2^100 * 2^100 * 2^100 * 2^100 * 2^100 * 2^100 * 2^100 * 2^100 * 2^100 * 2^100 * 2^100"]:
            with self.subTest(question=question[:30]):
                start = time.monotonic()
                self.assertIsNone(skill_answer(question))
                self.assertLess(time.monotonic() - start, 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
