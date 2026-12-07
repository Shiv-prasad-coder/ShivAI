
class Tokenizer:
    def __init__(self, text):
        # Special tokens used to identify conversation roles
        self.special_tokens = [
            "<|user|>",
            "<|assistant|>",
            "<|end|>"
        ]

        # Build character vocabulary
        self.chars = sorted(list(set(text)))

        # Assign IDs to normal characters
        self.char_to_id = {
            char: index for index, char in enumerate(self.chars)
        }

        # Assign IDs to special tokens after character IDs
        self.special_token_to_id = {
            token: len(self.chars) + index
            for index, token in enumerate(self.special_tokens)
        }

        # Total vocabulary size
        self.vocab_size = (
            len(self.chars) + len(self.special_tokens)
        )

        # Reverse mapping for decoding
        self.id_to_token = {
            index: char
            for index, char in enumerate(self.chars)
        }

        for token, token_id in self.special_token_to_id.items():
            self.id_to_token[token_id] = token

    def encode(self, text):
        tokens = []
        i = 0

        while i < len(text):
            matched = False

            # Check whether a special token starts here
            for token in self.special_tokens:
                if text.startswith(token, i):
                    tokens.append(self.special_token_to_id[token])
                    i += len(token)
                    matched = True
                    break

            if not matched:
                char = text[i]
                tokens.append(self.char_to_id[char])
                i += 1

        return tokens

    def decode(self, tokens):
        return "".join(
            self.id_to_token[token] for token in tokens
        )
