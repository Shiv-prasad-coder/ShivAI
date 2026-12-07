
from model.tokenizer import Tokenizer

sample_text = """
<|user|>
Hello ShivAI!
<|assistant|>
Hello! How can I help you?
<|end|>
"""

tokenizer = Tokenizer(sample_text)

encoded = tokenizer.encode(sample_text)
decoded = tokenizer.decode(encoded)

print("Vocabulary size:", tokenizer.vocab_size)
print("Special token IDs:", tokenizer.special_token_to_id)

print("\nEncoded tokens:")
print(encoded)

print("\nDecoded text:")
print(decoded)

print("\nRound-trip successful:", decoded == sample_text)
