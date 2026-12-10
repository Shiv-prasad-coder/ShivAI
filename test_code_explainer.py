"""Checks code detection, code explanations and "I will send you ..." messages.

Run:  python test_code_explainer.py
"""

from model.code_explainer import explain, extract_code
from model.intents import looks_like_long_text, upcoming_content

# message -> detected language
CODE = {
    "def add(a, b):\n    return a + b": "python",
    "explain this code: total = sum(range(10)); print(total)": "python",
    "what does this do:\n    for i in range(3):\n        print(i)": "python",
    "```python\nimport os\nprint(os.getcwd())\n```": "python",
    "def broken(:\n    return 1": "python",
    "x: int = 5": "python",
    "SELECT name FROM students WHERE marks > 90": "sql",
    "DELETE FROM logs": "sql",
    "const add = (a, b) => a + b;\nconsole.log(add(1, 2));": "javascript",
    "public class Main {\n  public static void main(String[] args) {\n    System.out.println(1);\n  }\n}": "java",
    "#include <stdio.h>\nint main() { printf(\"hi\"); return 0; }": "c",
    "<html><body><h1>Hi</h1><a href=\"/x\">x</a></body></html>": "html",
    "select name from users where id = 1": "sql",
    "export default function App() {\n  return null;\n}": "javascript",
}
NOT_CODE = [
    "explain me the code which i will give u", "what is python", "hello", "how r u", "python", "x",
    "who is apj abdul kalam", "I love programming: it is fun", "42", "what is 25*4",
    "show me taj mahal photos", "The quick brown fox (a mammal) jumps over the lazy dog.",
    "for example: this is a sentence", "Note: meeting at 5pm", "Q: what is python",
    # English that starts like code
    "how do i export my contacts to excel", "update me on the news from today",
    "select the best phone from these", "Einstein(1879)",
    # Too big or too deep to read: must not crash
    "x = " + "-" * 100000 + "1", "(" * 5000 + ")" * 5000,
]

# Explanations must mention these
EXPLANATIONS = {
    "def factorial(n):\n    if n <= 1:\n        return 1\n    return n * factorial(n - 1)": ["recursive", "factorial(n)"],
    "try:\n    x = int(input())\nexcept:\n    pass": ["bare `except:`"],
    "UPDATE users SET active = 0": ["every row"],
    "squares = [x * x for x in nums if x > 0]": ["for each", "where"],
    '""\nx = 1': ["docstring"],   # an empty docstring used to crash
}

ANNOUNCEMENTS = {
    "explain me the code which i will give u": "code", "i will give you some code, explain it": "code",
    "I'll paste my python script": "code", "explain my code": "code", "can you explain this code?": "code",
    "check my code": "code", "debug my program": "code", "I need help with my code": "code",
    "review my sql query": "code", "explain my python code": "code",
    "can i send you a paragraph?": "text", "let me share a file": "text", "can I upload a pdf": "text",
    "summarize the text i will send": "text", "explain the paragraph that i will paste": "text",
    "can i ask you something": "question", "i have a doubt": "question",
}
NOT_ANNOUNCEMENTS = [
    "explain python", "explain sql", "explain html", "explain java", "explain the function",
    "explain algorithm", "explain a class", "explain recursion", "what is python",
    "explain machine learning", "how r u", "tell me about java", "i want to learn coding",
    "let me think", "i will go to sleep", "what is a function",
]


def main():
    failures = 0
    for message, language in CODE.items():
        got = extract_code(message)[1]
        if got != language:
            failures += 1
            print(f"FAIL code      {message[:40]!r}: got {got}, want {language}")
    for message in NOT_CODE:
        if extract_code(message)[0]:
            failures += 1
            print(f"FAIL not-code  {message!r}: detected {extract_code(message)[1]}")
    for code, phrases in EXPLANATIONS.items():
        text = explain(*extract_code(code))
        for phrase in phrases:
            if phrase not in text:
                failures += 1
                print(f"FAIL explain   {code[:30]!r}: missing {phrase!r}")
    for message, kind in ANNOUNCEMENTS.items():
        got = upcoming_content(message)
        if not got or got[0] != kind:
            failures += 1
            print(f"FAIL announce  {message!r}: got {got and got[0]}, want {kind}")
    for message in NOT_ANNOUNCEMENTS:
        if upcoming_content(message):
            failures += 1
            print(f"FAIL not-announce {message!r}")
    if looks_like_long_text("Python is a language. " * 3) or not looks_like_long_text(
            "Climate change refers to long-term shifts in temperatures and weather patterns. "
            "Such shifts can be natural, due to changes in the sun's activity or large volcanic "
            "eruptions. But since the 1800s, human activities have been the main driver of climate "
            "change, primarily due to the burning of fossil fuels like coal, oil and gas."):
        failures += 1
        print("FAIL long-text detection")

    total = (len(CODE) + len(NOT_CODE) + sum(len(p) for p in EXPLANATIONS.values())
             + len(ANNOUNCEMENTS) + len(NOT_ANNOUNCEMENTS) + 1)
    print(f"\n{total - failures}/{total} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)
