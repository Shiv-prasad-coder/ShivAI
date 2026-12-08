"""Tests for Stack Overflow answers to coding questions.

Run:  python -m unittest test_stackoverflow -v
Network calls are replaced by fake responses.
"""

import unittest
from unittest import mock

from model import stackoverflow as so

SORT_QUESTION = {"question_id": 613183, "title": "How do I sort a dictionary by value?",
                 "link": "https://stackoverflow.com/questions/613183", "score": 3500,
                 "tags": ["python", "sorting", "dictionary"]}
VARIANT = {"question_id": 11932729, "title": "How to sort a Python dictionary by value?",
           "link": "https://stackoverflow.com/questions/11932729", "score": 40,
           "tags": ["python", "dictionary"]}
UNRELATED = {"question_id": 379906, "title": "How do I parse a string to a float or int?",
             "link": "https://stackoverflow.com/questions/379906", "score": 3000,
             "tags": ["python", "string", "parsing"]}
ANSWER = {"answer_id": 613218, "score": 6000, "owner": {"display_name": "Devin &amp; Co"},
          "body": "<p>Use <code>sorted</code> with a <strong>key</strong>:</p>"
                  "<pre><code>dict(sorted(x.items(), key=lambda item: item[1]))\n</code></pre>"
                  "<p>See <a href=\"https://docs.python.org\">the docs</a>.</p>"
                  "<ul><li>fast</li><li>simple &lt;3</li></ul>"}


class DetectionTests(unittest.TestCase):
    def test_coding_questions(self):
        for question in ["how do I sort a dictionary by value", "how to reverse a string in python",
                         "why is my git push rejected", "difference between list and tuple in python",
                         "TypeError: list indices must be integers or slices, not str",
                         "how to center a div in css", "how can i undo a git commit",
                         "python list vs tuple", "my sql query is not working"]:
            with self.subTest(question=question):
                self.assertTrue(so.is_coding_question(question))

    def test_other_questions(self):
        for question in ["what is python", "how are you", "how to make tea", "who is the president",
                         "python", "how to lose weight", "what is the capital of france",
                         "error", "how does a car engine work"]:
            with self.subTest(question=question):
                self.assertFalse(so.is_coding_question(question))


class MatchingTests(unittest.TestCase):
    def test_prefers_the_most_upvoted_matching_question(self):
        match = so._best_match("how do I sort a dictionary by value", [VARIANT, UNRELATED, SORT_QUESTION])
        self.assertEqual(match["question_id"], 613183)

    def test_the_action_word_must_be_in_the_title(self):
        # "string" and "python" alone must not match a question about parsing
        self.assertIsNone(so._best_match("how to reverse a string in python", [UNRELATED]))

    def test_nothing_relevant(self):
        self.assertIsNone(so._best_match("how to undo a git commit", [UNRELATED]))
        self.assertIsNone(so._best_match("how to", [UNRELATED]))


class FormattingTests(unittest.TestCase):
    def test_html_to_markdown(self):
        text, cut = so.to_markdown(ANSWER["body"], "python")
        self.assertFalse(cut)
        self.assertIn("Use `sorted` with a **key**:", text)
        self.assertIn("```python\ndict(sorted(x.items(), key=lambda item: item[1]))\n```", text)
        self.assertIn("See [the docs](https://docs.python.org).", text)
        self.assertIn("- fast", text)
        self.assertIn("- simple <3", text)

    def test_code_keeps_its_spacing_and_symbols(self):
        text, _ = so.to_markdown("<pre><code>if x &lt; 3:\n    print(&quot;hi&quot;)\n</code></pre>")
        self.assertEqual(text, '```\nif x < 3:\n    print("hi")\n```')

    def test_long_answers_are_cut_between_blocks(self):
        body = "".join(f"<p>{'word ' * 100}</p><pre><code>line {i}\n</code></pre>" for i in range(20))
        text, cut = so.to_markdown(body)
        self.assertTrue(cut)
        self.assertLessEqual(len(text), so.MAX_CHARS + 600)
        self.assertEqual(text.count("```") % 2, 0)  # never cut inside a code block

    def test_answer_has_link_author_and_license(self):
        text = so.format_answer(SORT_QUESTION, ANSWER)
        self.assertTrue(text.startswith("**[How do I sort a dictionary by value?]"
                                        "(https://stackoverflow.com/questions/613183)**"))
        self.assertIn("[Answer](https://stackoverflow.com/a/613218) by Devin & Co on Stack Overflow", text)
        self.assertIn("6,000 votes", text)
        self.assertIn("CC BY-SA", text)


class AnswerTests(unittest.TestCase):
    def setUp(self):
        so.answer.cache_clear()
        self.addCleanup(so.answer.cache_clear)

    def test_full_answer(self):
        calls = []

        def fake_get(url, **params):
            calls.append((url, params))
            if url.endswith("/search/advanced"):
                return {"items": [VARIANT, SORT_QUESTION]}
            return {"items": [ANSWER]}

        with mock.patch("model.stackoverflow._get", side_effect=fake_get):
            text = so.answer("how do I sort a dictionary by value in python")
        self.assertIn("```python", text)
        self.assertEqual(calls[0][1]["tagged"], "python")
        self.assertTrue(calls[1][0].endswith("/questions/613183/answers"))

    def test_no_results_or_offline(self):
        with mock.patch("model.stackoverflow._get", return_value=None):
            self.assertIsNone(so.answer("how to undo a git commit"))
        with mock.patch("model.stackoverflow._get", return_value={"items": [UNRELATED]}):
            self.assertIsNone(so.answer("how to reverse a string in python"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
