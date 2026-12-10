"""Tests for currency rates, news, world time and the visitor-timezone clock.

Run:  python -m unittest test_live -v
Network calls are replaced by fake responses.
"""

import unittest
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timezone
from unittest import mock

from model import live
from model.skills import skill_answer

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)


class CurrencyRequestTests(unittest.TestCase):
    def test_conversions(self):
        cases = {
            "100 usd to inr": (100.0, "USD", "INR"),
            "convert 50 euros into rupees": (50.0, "EUR", "INR"),
            "how much is 10 pounds in rupees": (10.0, "GBP", "INR"),
            "usd to inr": (1.0, "USD", "INR"),
            "$100 to inr": (100.0, "USD", "INR"),
            "£50 in rupees": (50.0, "GBP", "INR"),
            "€1,250.50 to usd": (1250.5, "EUR", "USD"),
            "5k usd in inr": (5000.0, "USD", "INR"),
            "1,000 inr to usd": (1000.0, "INR", "USD"),
            "euro to yen": (1.0, "EUR", "JPY"),
            "What is 100 USD in INR?": (100.0, "USD", "INR"),
            "convert 20 singapore dollars to rupees": (20.0, "SGD", "INR"),
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(live.currency_request(question), expected)

    def test_rate_questions_default_to_rupees(self):
        for question in ["dollar rate", "dollar rate today", "euro exchange rate", "what is the pound rate"]:
            with self.subTest(question=question):
                amount, _, target = live.currency_request(question)
                self.assertEqual((amount, target), (1.0, "INR"))

    def test_not_currency(self):
        for question in ["convert 5 km to miles", "what is python", "inr rate", "100 to 200",
                         "time to go", "usd to usd", "how to cook rice", "go to school"]:
            with self.subTest(question=question):
                self.assertIsNone(live.currency_request(question))


class CurrencyAnswerTests(unittest.TestCase):
    def fake_get(self, url, **params):
        if url.endswith("/currencies"):
            return {"USD": "US Dollar", "INR": "Indian Rupee", "EUR": "Euro"}
        return {"amount": params["amount"], "base": params["from"], "date": "2026-12-07",
                "rates": {params["to"]: params["amount"] * 92.73}}

    def setUp(self):
        live._supported.cache_clear()
        patcher = mock.patch("model.live._get", side_effect=self.fake_get)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(live._supported.cache_clear)

    def test_conversion_answer(self):
        answer = live.convert(100, "USD", "INR")
        self.assertIn("100.00 USD = 9,273.00 INR", answer)
        self.assertIn("1 USD = 92.7300 INR", answer)
        self.assertIn("2026-12-07", answer)

    def test_unsupported_currency(self):
        self.assertIn("don't have rates for **AED**", live.convert(1, "AED", "INR"))

    def test_service_down(self):
        live._supported.cache_clear()
        with mock.patch("model.live._get", return_value=None):
            self.assertIsNone(live.convert(1, "USD", "INR"))


class NewsRequestTests(unittest.TestCase):
    def test_top_headlines(self):
        for question in ["latest news", "news", "today's news", "top headlines", "what's the news",
                         "what is the news today", "what are the headlines", "breaking news",
                         "show me the latest news"]:
            with self.subTest(question=question):
                self.assertEqual(live.news_request(question), "")

    def test_news_about_a_topic(self):
        cases = {"news about isro": "isro", "cricket news": "cricket", "tech news today": "tech",
                 "latest news on india": "india", "show me news about elon musk": "elon musk",
                 "bollywood news": "bollywood", "headlines about the budget": "the budget"}
        for question, topic in cases.items():
            with self.subTest(question=question):
                self.assertEqual(live.news_request(question), topic)

    def test_not_news(self):
        for question in ["what is news", "fake news", "news reporter salary", "who is the news anchor",
                         "what is python", "who is news"]:
            with self.subTest(question=question):
                self.assertIsNone(live.news_request(question))


class NewsFormattingTests(unittest.TestCase):
    RSS = """<rss><channel>
      <item><title>ISRO launches new satellite - The Hindu</title><link>https://example.com/1</link>
        <pubDate>Tue, 08 Dec 2026 04:00:00 GMT</pubDate><source>The Hindu</source></item>
      <item><title>Rocket [test] passes checks - BBC</title><link>https://example.com/2</link>
        <pubDate>Mon, 07 Dec 2026 06:00:00 GMT</pubDate><source>BBC</source></item>
      <item><title>Third story</title><link>https://example.com/3</link></item>
    </channel></rss>"""

    def test_headlines_with_source_and_age(self):
        text = live.format_news(ElementTree.fromstring(self.RSS), "isro", now=NOW)
        self.assertIn("### 📰 Latest news about isro", text)
        self.assertIn("1. [ISRO launches new satellite](https://example.com/1)", text)
        self.assertIn("_The Hindu · 2 h ago_", text)
        self.assertIn("_BBC · 1 d ago_", text)
        self.assertIn("Rocket (test) passes checks", text)  # brackets can't break the link
        self.assertIn("3. [Third story](https://example.com/3)", text)

    def test_count_limit_and_top_headline_title(self):
        text = live.format_news(ElementTree.fromstring(self.RSS), "", count=2, now=NOW)
        self.assertIn("### 📰 Top headlines", text)
        self.assertNotIn("Third story", text)

    def test_no_results(self):
        empty = ElementTree.fromstring("<rss><channel></channel></rss>")
        self.assertIn("couldn't find any recent news about **zorb**", live.format_news(empty, "zorb"))
        self.assertIsNone(live.format_news(empty, ""))

    def test_offline_returns_nothing(self):
        with mock.patch.dict("os.environ", {"SHIVAI_OFFLINE": "1"}):
            self.assertIsNone(live.news("isro"))


class WorldTimeTests(unittest.TestCase):
    def test_requests(self):
        cases = {"time in london": "london", "what time is it in tokyo": "tokyo",
                 "current time in new york": "new york", "london time": "london",
                 "tokyo time now": "tokyo", "what is the time in delhi": "delhi",
                 "What's the time in Paris?": "Paris"}
        for question, place in cases.items():
            with self.subTest(question=question):
                self.assertEqual(live.world_time_request(question), place)

    def test_not_world_time(self):
        for question in ["what time is it", "time in my city", "dinner time", "screen time",
                         "time complexity", "what is time", "half time", "prime time"]:
            with self.subTest(question=question):
                self.assertIsNone(live.world_time_request(question))

    def test_answer(self):
        tokyo = {"results": [{"name": "Tokyo", "admin1": "Tokyo", "country": "Japan",
                              "timezone": "Asia/Tokyo"}]}
        with mock.patch("model.live._get", return_value=tokyo):
            text = live.world_time("tokyo", now=NOW)
        self.assertIn("3:00 PM in Tokyo, Tokyo, Japan", text)
        self.assertIn("Tuesday, 08 December 2026 · UTC+9", text)

    def test_half_hour_and_quarter_hour_zones(self):
        for zone, label in [("Asia/Kolkata", "UTC+5:30"), ("Asia/Kathmandu", "UTC+5:45"),
                            ("America/New_York", "UTC-5")]:
            data = {"results": [{"name": "X", "timezone": zone}]}
            with self.subTest(zone=zone), mock.patch("model.live._get", return_value=data):
                self.assertIn(label, live.world_time("x", now=NOW))

    def test_unknown_place(self):
        with mock.patch("model.live._get", return_value={"results": []}):
            self.assertIsNone(live.world_time("zzzz"))


class LocalTimeTests(unittest.TestCase):
    def test_uses_the_visitors_timezone(self):
        fixed = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

        with mock.patch("model.skills.datetime", FakeDatetime):
            self.assertEqual(skill_answer("what time is it", "Asia/Kolkata"), "It is 11:30 AM.")
            self.assertEqual(skill_answer("what time is it", "America/New_York"), "It is 1:00 AM.")
            self.assertEqual(skill_answer("what time is it", "Not/AZone"), "It is 6:00 AM.")

    def test_time_in_another_city_is_left_to_the_world_clock(self):
        self.assertIsNone(skill_answer("what time is it in tokyo", "Asia/Kolkata"))

class WeatherRequestTests(unittest.TestCase):
    def test_weather_questions(self):
        from model.web import weather_request
        cases = {
            "weather in delhi": "delhi", "what's the weather like in Paris?": "Paris",
            "temperature in london today": "london", "is it raining in mumbai": "mumbai",
            "how hot is it in dubai": "dubai", "forecast for tokyo tomorrow": "tokyo",
            "will it rain tomorrow in chennai": "chennai",
        }
        for question, place in cases.items():
            with self.subTest(question=question):
                self.assertEqual(weather_request(question), place)

    def test_not_weather(self):
        from model.web import weather_request
        for question in ["next train for mumbai", "structure of the brain of a human",
                         "how to treat a cold in children", "climate of india",
                         "hot dogs in new york", "the rain in spain"]:
            with self.subTest(question=question):
                self.assertIsNone(weather_request(question))

if __name__ == "__main__":
    unittest.main(verbosity=1)
