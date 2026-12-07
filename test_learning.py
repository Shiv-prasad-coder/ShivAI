from collections import Counter

with open("dataset/conversations.txt", "r", encoding="utf-8") as file:
    text = file.read()

lines = [line.strip() for line in text.splitlines() if line.strip()]

counter = Counter(lines)

print("Total non-empty lines:", len(lines))
print("Unique lines:", len(counter))
print("Repeated lines:", sum(count - 1 for count in counter.values()))
print("Most repeated lines:")

for line, count in counter.most_common(10):
    if count > 1:
        print(f"{count} times: {line}")