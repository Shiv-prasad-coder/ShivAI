
import os
import random
import torch

from model.tokenizer import Tokenizer


# Load formatted conversations
with open(
    "dataset/formatted_conversations.txt",
    "r",
    encoding="utf-8"
) as file:
    text = file.read()


# Separate complete conversations
conversations = [
    item.strip()
    for item in text.split("<|end|>")
    if item.strip()
]


# Shuffle and split conversations
random.seed(42)
random.shuffle(conversations)

split_index = int(0.9 * len(conversations))

train_conversations = conversations[:split_index]
val_conversations = conversations[split_index:]


# Create shared tokenizer (larger vocab = more whole-word tokens,
# which a small model finds much easier to spell correctly)
TARGET_VOCAB_SIZE = 1500
RESUME_FROM = os.environ.get("SHIVAI_RESUME_FROM")

if RESUME_FROM:
    # Resuming: reuse the checkpoint's vocabulary (building it takes ~30 minutes)
    _checkpoint = torch.load(RESUME_FROM, map_location="cpu", weights_only=True)
    tokenizer = Tokenizer.from_merges(text, _checkpoint["merges"])
    if tokenizer.vocab_size != _checkpoint["vocab_size"]:
        raise RuntimeError(
            "The dataset changed since this checkpoint was trained, so its vocabulary "
            "no longer fits. Train from scratch instead (without --resume).")
    del _checkpoint
else:
    tokenizer = Tokenizer(text, target_vocab_size=TARGET_VOCAB_SIZE)

assistant_id = tokenizer.special_token_to_id["<|assistant|>"]
end_id = tokenizer.special_token_to_id["<|end|>"]


# Configuration
batch_size = 4
block_size = 256


def encode_conversation(conversation):
    full_text = conversation + "<|end|>"

    tokens = tokenizer.encode(full_text)

    # Create assistant-only mask
    mask = []
    inside_assistant = False

    for token in tokens:
        if token == assistant_id:
            mask.append(False)
            inside_assistant = True

        elif token == end_id:
            mask.append(inside_assistant)
            inside_assistant = False

        else:
            mask.append(inside_assistant)

    tokens = torch.tensor(tokens, dtype=torch.long)
    mask = torch.tensor(mask, dtype=torch.bool)

    return tokens, mask


# Encode each conversation separately
train_encoded = [
    encode_conversation(c)
    for c in train_conversations
]

val_encoded = [
    encode_conversation(c)
    for c in val_conversations
]


def get_batch(split):
    dataset = train_encoded if split == "train" else val_encoded

    batch_x = []
    batch_y = []
    batch_masks = []

    for _ in range(batch_size):

        # Select one complete conversation
        index = random.randrange(len(dataset))

        tokens, token_mask = dataset[index]

        # Input predicts the next token
        x = tokens[:-1]
        y = tokens[1:]
        mask = token_mask[1:]

        # Limit sequence length
        x = x[:block_size]
        y = y[:block_size]
        mask = mask[:block_size]

        # Pad shorter conversations
        padding = block_size - len(x)

        if padding > 0:
            x = torch.cat([
                x,
                torch.full((padding,), end_id, dtype=torch.long)
            ])

            y = torch.cat([
                y,
                torch.full((padding,), end_id, dtype=torch.long)
            ])

            mask = torch.cat([
                mask,
                torch.zeros(padding, dtype=torch.bool)
            ])

        batch_x.append(x)
        batch_y.append(y)
        batch_masks.append(mask)

    return (
        torch.stack(batch_x),
        torch.stack(batch_y),
        torch.stack(batch_masks)
    )


if __name__ == "__main__":

    x, y, mask = get_batch("train")

    print("Total conversations:", len(conversations))
    print("Training conversations:", len(train_conversations))
    print("Validation conversations:", len(val_conversations))

    print("Vocabulary size:", tokenizer.vocab_size)

    print("Input shape:", x.shape)
    print("Target shape:", y.shape)
    print("Mask shape:", mask.shape)

    print("Assistant tokens:", mask.sum().item())
    print("Non-assistant tokens:", (~mask).sum().item())

    print("\n--- SAMPLE CONVERSATION ---")

    print("INPUT:")
    print(tokenizer.decode(x[0].tolist()))

    print("\nTARGET:")
    print(tokenizer.decode(y[0].tolist()))
