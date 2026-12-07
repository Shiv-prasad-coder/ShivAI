
from collections import Counter


class Tokenizer:
    def __init__(self, text, target_vocab_size=512):
        self._original_text = text

        self.special_tokens = [
            "<|user|>",
            "<|assistant|>",
            "<|end|>"
        ]

        self.sequences = self._split_into_sequences(text)

        self.vocab = set()

        for sequence in self.sequences:
            self.vocab.update(sequence)

        self.vocab.update(self.special_tokens)

        self.merges = []

        while len(self.vocab) < target_vocab_size:
            pair_counts = Counter()

            for sequence in self.sequences:
                for i in range(len(sequence) - 1):
                    pair_counts[(sequence[i], sequence[i + 1])] += 1

            if not pair_counts:
                break

            best_pair, frequency = pair_counts.most_common(1)[0]

            if frequency < 2:
                break

            merged_token = best_pair[0] + best_pair[1]

            self.merges.append(best_pair)
            self.vocab.add(merged_token)

            for i, sequence in enumerate(self.sequences):
                new_sequence = []
                j = 0

                while j < len(sequence):
                    if (
                        j < len(sequence) - 1
                        and (sequence[j], sequence[j + 1]) == best_pair
                    ):
                        new_sequence.append(merged_token)
                        j += 2
                    else:
                        new_sequence.append(sequence[j])
                        j += 1

                self.sequences[i] = new_sequence

        self._build_mappings()

    def _split_into_sequences(self, text):
        sequences = []
        current = ""
        i = 0

        while i < len(text):
            matched = None

            for token in self.special_tokens:
                if text.startswith(token, i):
                    matched = token
                    break

            if matched:
                if current:
                    sequences.append(list(current))
                    current = ""

                sequences.append([matched])
                i += len(matched)

            elif text[i].isspace():
                if current:
                    sequences.append(list(current))
                    current = ""

                whitespace = ""

                while i < len(text) and text[i].isspace():
                    whitespace += text[i]
                    i += 1

                sequences.append([whitespace])

            else:
                current += text[i]
                i += 1

        if current:
            sequences.append(list(current))

        return sequences

    def _build_mappings(self):
        self.token_to_id = {
            token: index
            for index, token in enumerate(sorted(self.vocab))
        }

        self.id_to_token = {
            index: token
            for token, index in self.token_to_id.items()
        }

        self.special_token_to_id = {
            token: self.token_to_id[token]
            for token in self.special_tokens
        }

        self.vocab_size = len(self.vocab)

    def encode(self, text):
        sequences = self._split_into_sequences(text)
        token_ids = []

        for sequence in sequences:
            for left, right in self.merges:
                merged = []
                i = 0

                while i < len(sequence):
                    if (
                        i < len(sequence) - 1
                        and sequence[i] == left
                        and sequence[i + 1] == right
                    ):
                        merged.append(left + right)
                        i += 2
                    else:
                        merged.append(sequence[i])
                        i += 1

                sequence = merged

            for token in sequence:
                if token not in self.token_to_id:
                    raise ValueError(f"Unknown token: {token}")

                token_ids.append(self.token_to_id[token])

        return token_ids

    def decode(self, tokens):
        return "".join(self.id_to_token[token] for token in tokens)

    @classmethod
    def from_merges(cls, text, merges):
        """Rebuild a trained tokenizer without re-running BPE training."""
        tokenizer = cls.__new__(cls)
        tokenizer._original_text = text
        tokenizer.special_tokens = ["<|user|>", "<|assistant|>", "<|end|>"]
        tokenizer.rebuild_from_merges(merges)
        return tokenizer

    def rebuild_from_merges(self, merges):
        self.merges = list(merges)
        self.vocab = set()

        for sequence in self._split_into_sequences(self._original_text):
            self.vocab.update(sequence)

        for left, right in self.merges:
            self.vocab.add(left + right)

        self._build_mappings()
