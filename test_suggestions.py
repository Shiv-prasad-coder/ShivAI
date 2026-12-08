"""Tests for the follow-up buttons under answers.

Run:  python -m unittest test_suggestions -v
Wikipedia is replaced by a fake article, so no internet is needed.
"""

import os
import unittest
from unittest import mock

from streamlit.testing.v1 import AppTest

from model.suggestions import clean_name, follow_ups, kind_of

FAKE_ARTICLE = {
    "title": "Zara Example", "description": "Indian cricketer (born 1990)",
    "text": "Zara Example is an Indian cricketer.", "image": None,
    "url": "https://en.wikipedia.org/wiki/Zara_Example",
}
FAKE_PARAGRAPHS = [
    "Zara Example (born 4 May 1990) is an Indian cricketer who plays for Mumbai in domestic cricket.",
    "She was born in Pune, Maharashtra, and studied commerce at Example University before turning professional.",
]


class KindTests(unittest.TestCase):
    def test_people(self):
        for description in ["Indian cricketer (born 1988)", "President of India from 2002 to 2007",
                            "German-born theoretical physicist (1879–1955)", "American actress",
                            "Founder of Example Inc."]:
            with self.subTest(description=description):
                self.assertEqual(kind_of(description), "person")

    def test_places(self):
        for description in ["Marble mausoleum in Agra, India", "Capital city of France",
                            "Highest mountain on Earth", "River in South America"]:
            with self.subTest(description=description):
                self.assertEqual(kind_of(description), "place")

    def test_organisations(self):
        for description in ["Mumbai-based cricket franchise in the Indian Premier League",
                            "American multinational technology company", "Football club in Spain"]:
            with self.subTest(description=description):
                self.assertEqual(kind_of(description), "organisation")

    def test_things(self):
        for description in ["General-purpose programming language", "Compact astronomical body", "", None]:
            with self.subTest(description=description):
                self.assertEqual(kind_of(description), "thing")

    def test_clean_name(self):
        self.assertEqual(clean_name("Python (programming language)"),
                         ("Python", "Python programming language"))
        self.assertEqual(clean_name("Taj Mahal"), ("Taj Mahal", "Taj Mahal"))


class FollowUpTests(unittest.TestCase):
    def labels(self, *args, **kwargs):
        return [label for label, _ in follow_ups(*args, **kwargs)]

    def test_person(self):
        options = follow_ups("wikipedia", "Virat Kohli", "Indian cricketer (born 1988)")
        self.assertEqual(options[0], ("🎂 When was Virat Kohli born?", "When was Virat Kohli born?"))
        self.assertIn(("📖 Tell me more", "Tell me more"), options)

    def test_place(self):
        self.assertTrue(self.labels("wikipedia", "Taj Mahal", "Marble mausoleum in Agra")[0]
                        .startswith("📍 Where is Taj Mahal"))

    def test_organisation(self):
        self.assertTrue(self.labels("wikipedia", "Google", "American technology company")[0]
                        .startswith("📅 When was Google founded"))

    def test_thing_has_photos_and_more(self):
        self.assertEqual(self.labels("wikipedia", "Black hole", "Compact astronomical body"),
                         ["🖼️ Photos of Black hole", "📖 Tell me more"])

    def test_photo_prompt_keeps_the_disambiguation(self):
        options = dict(follow_ups("wikipedia", "Python (programming language)", ""))
        self.assertEqual(options["🖼️ Photos of Python"], "Show photos of Python programming language")

    def test_pictures_and_knowledge_base(self):
        self.assertEqual(self.labels("web-images", "taj mahal"), ["🖼️ More photos", "🌐 About taj mahal"])
        self.assertEqual(self.labels("dataset", "python"), ["🌐 python on Wikipedia", "🖼️ Photos of python"])

    def test_files(self):
        self.assertEqual(self.labels("file:report.pdf"), ["📝 Summarize", "🔑 Keywords"])

    def test_nothing_for_other_answers(self):
        for source in ["skill", "weather", "dictionary", "code", "unknown", None]:
            self.assertEqual(follow_ups(source, "Taj Mahal", "Marble mausoleum"), [], source)
        self.assertEqual(follow_ups("dataset", None), [])

    def test_the_question_just_asked_is_not_suggested(self):
        labels = self.labels("wikipedia", "Virat Kohli", "Indian cricketer",
                             question="When was Virat Kohli born?")
        self.assertNotIn("🎂 When was Virat Kohli born?", labels)


class FollowUpUiTests(unittest.TestCase):
    def setUp(self):
        os.environ["SHIVAI_OFFLINE"] = "1"
        self.patches = [
            mock.patch("model.web.wikipedia",
                       side_effect=lambda q: dict(FAKE_ARTICLE) if "zara" in q.lower() else None),
            mock.patch("model.web.article_paragraphs", return_value=FAKE_PARAGRAPHS),
        ]
        for patch in self.patches:
            patch.start()
        import model.context
        model.context._article_document.cache_clear()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        os.environ.pop("SHIVAI_OFFLINE", None)

    def buttons(self, at):
        return [b for b in at.button if b.key and b.key.startswith("follow-up-")]

    def ask(self, at, text):
        at.chat_input[0].set_value(text).run()
        self.assertEqual([e.value for e in at.exception], [])

    def test_buttons_appear_and_work(self):
        at = AppTest.from_file("app.py", default_timeout=180).run()
        self.ask(at, "who is zara example")
        labels = [b.label for b in self.buttons(at)]
        self.assertEqual(labels[0], "🎂 When was Zara Example born?")
        self.buttons(at)[0].click().run()
        answer = at.chat_message[-1].markdown[0].value
        self.assertIn("born 4 May 1990", answer)
        self.assertEqual(at.chat_message[-2].markdown[0].value, "When was Zara Example born?")

    def test_only_the_latest_answer_has_buttons(self):
        at = AppTest.from_file("app.py", default_timeout=180).run()
        self.ask(at, "who is zara example")
        self.ask(at, "hi")
        self.assertEqual(self.buttons(at), [])  # "hi" has none, and the old ones are gone

    def test_knowledge_base_topic_gets_buttons_but_small_talk_does_not(self):
        at = AppTest.from_file("app.py", default_timeout=180).run()
        self.ask(at, "what is python")
        # The name comes from the matched question "What is Python?"
        self.assertEqual([b.label for b in self.buttons(at)],
                         ["🌐 Python on Wikipedia", "🖼️ Photos of Python"])
        self.ask(at, "how are you")
        self.assertEqual(self.buttons(at), [])


class WikipediaButtonTests(unittest.TestCase):
    """The "🌐 ... on Wikipedia" button sends "Wikipedia <full name>"; names with
    initials must be looked up, while typo fragments still aren't."""

    def test_names_with_initials_are_looked_up(self):
        from model.web import worth_looking_up
        for topic in ["a. p. j. abdul kalam", "A. P. J. Abdul Kalam", "J.K. Rowling",
                      "who is j. k. rowling", "M. S. Dhoni", "C. V. Raman"]:
            with self.subTest(topic=topic):
                self.assertTrue(worth_looking_up(topic))

    def test_fragments_are_still_ignored(self):
        from model.web import worth_looking_up
        for text in ["df\\", "ok k", "a. b.", "x.", "j.", "a b c"]:
            with self.subTest(text=text):
                self.assertFalse(worth_looking_up(text))


if __name__ == "__main__":
    unittest.main(verbosity=1)
