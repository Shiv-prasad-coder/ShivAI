
from pathlib import Path

# Read original dataset
input_file = Path("dataset/conversations.txt")

text = input_file.read_text(encoding="utf-8")

# Separate examples using blank lines
examples = [
    example.strip()
    for example in text.split("\n\n")
    if example.strip()
]

formatted_examples = []

for example in examples:

    lines = [
        line.strip()
        for line in example.splitlines()
        if line.strip()
    ]

    # First line is the user message
    user_message = lines[0]

    # Remaining lines form the assistant response
    assistant_message = "\n".join(lines[1:])

    if not assistant_message:
        continue

    formatted = (
        "<|user|>\n"
        + user_message
        + "\n<|assistant|>\n"
        + assistant_message
        + "\n<|end|>"
    )

    formatted_examples.append(formatted)

# Save converted dataset separately
output_file = Path("dataset/formatted_conversations.txt")

output_file.write_text(
    "\n\n".join(formatted_examples),
    encoding="utf-8"
)

print("Dataset conversion completed!")
print("Original examples:", len(examples))
print("Converted examples:", len(formatted_examples))
print("Output file:", output_file)
print("\nFirst 3 converted examples:\n")

for example in formatted_examples[3:8]:
    print(example)
    print("-" * 50)
formatted_text = output_file.read_text(encoding="utf-8")

print("\nDataset validation:")
print("Total characters:", len(formatted_text))
print("User markers:", formatted_text.count("<|user|>"))
print("Assistant markers:", formatted_text.count("<|assistant|>"))
print("End markers:", formatted_text.count("<|end|>"))
invalid_examples = []

for index, example in enumerate(formatted_examples):
    if (
        example.count("<|user|>") != 1
        or example.count("<|assistant|>") != 1
        or example.count("<|end|>") != 1
        or not (
            example.index("<|user|>")
            < example.index("<|assistant|>")
            < example.index("<|end|>")
        )
    ):
        invalid_examples.append(index + 1)

print("\nStructural validation:")
print("Invalid examples:", len(invalid_examples))
print("Invalid example numbers:", invalid_examples)