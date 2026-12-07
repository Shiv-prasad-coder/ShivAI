"""Epoch-based CPU-friendly training script for ShivAI.

Run from the project root:
    python -m model.train

This keeps the existing ShivAI architecture and checkpoint format. It trains
on every training conversation once per epoch and dynamically pads each batch
instead of padding every sample to the full 256-token context window.
"""

import math
import random

import torch

from model.transformer import ShivAI, BLOCK_SIZE, BATCH_SIZE
from model.data_loader import train_encoded, val_encoded, tokenizer


# Training configuration
MAX_EPOCHS = 100
LEARNING_RATE = 0.001
EVALUATE_EVERY_EPOCHS = 10

# Reproducible initialization and epoch shuffling
random.seed(42)
torch.manual_seed(42)


def make_batch(samples):
    """Build a batch with padding only up to its longest conversation."""
    prepared = []

    for tokens, token_mask in samples:
        # The model input is one token shorter than the full conversation.
        tokens = tokens[: BLOCK_SIZE + 1]
        token_mask = token_mask[: BLOCK_SIZE + 1]

        x = tokens[:-1]
        y = tokens[1:]
        target_mask = token_mask[1:]
        prepared.append((x, y, target_mask))

    max_length = max(len(x) for x, _, _ in prepared)
    end_id = tokenizer.special_token_to_id["<|end|>"]

    batch_x = []
    batch_y = []
    batch_masks = []

    for x, y, target_mask in prepared:
        padding = max_length - len(x)

        if padding:
            pad_tokens = torch.full(
                (padding,), end_id, dtype=torch.long
            )
            pad_mask = torch.zeros(padding, dtype=torch.bool)

            x = torch.cat((x, pad_tokens))
            y = torch.cat((y, pad_tokens))
            target_mask = torch.cat((target_mask, pad_mask))

        batch_x.append(x)
        batch_y.append(y)
        batch_masks.append(target_mask)

    return (
        torch.stack(batch_x),
        torch.stack(batch_y),
        torch.stack(batch_masks),
    )


def epoch_batches(dataset):
    """Yield shuffled mini-batches, visiting every sample once per epoch."""
    indices = list(range(len(dataset)))
    random.shuffle(indices)

    for start in range(0, len(indices), BATCH_SIZE):
        selected = indices[start : start + BATCH_SIZE]
        yield make_batch([dataset[index] for index in selected])


@torch.no_grad()
def evaluate(dataset, model):
    """Return exact token-weighted assistant loss for the full dataset."""
    was_training = model.training
    model.eval()

    total_loss = 0.0
    total_assistant_tokens = 0

    for tokens, token_mask in dataset:
        tokens = tokens[: BLOCK_SIZE + 1]
        token_mask = token_mask[: BLOCK_SIZE + 1]

        x = tokens[:-1].unsqueeze(0)
        y = tokens[1:].unsqueeze(0)
        loss_mask = token_mask[1:].unsqueeze(0)

        assistant_tokens = int(loss_mask.sum().item())
        if assistant_tokens == 0:
            continue

        _, loss = model(x, y, loss_mask)
        total_loss += loss.item() * assistant_tokens
        total_assistant_tokens += assistant_tokens

    if was_training:
        model.train()

    if total_assistant_tokens == 0:
        raise RuntimeError("Dataset contains no assistant target tokens.")

    return total_loss / total_assistant_tokens


def save_checkpoint(path, model, train_loss, val_loss):
    torch.save(
        {
            "model_state_dict": model.state_dict(),
            "vocab_size": tokenizer.vocab_size,
            "merges": tokenizer.merges,
            "special_tokens": tokenizer.special_tokens,
            "block_size": BLOCK_SIZE,
            "train_loss": train_loss,
            "val_loss": val_loss,
        },
        path,
    )


def main():
    if not train_encoded or not val_encoded:
        raise RuntimeError("Training or validation dataset is empty.")

    model = ShivAI(vocab_size=tokenizer.vocab_size)
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=LEARNING_RATE,
    )

    steps_per_epoch = math.ceil(len(train_encoded) / BATCH_SIZE)

    print("Starting ShivAI epoch-based training...")
    print(f"Training conversations: {len(train_encoded)}")
    print(f"Validation conversations: {len(val_encoded)}")
    print(f"Vocabulary size: {tokenizer.vocab_size}")
    print(f"Batch size: {BATCH_SIZE}")
    print(f"Steps per epoch: {steps_per_epoch}")
    print(f"Total planned optimizer steps: {steps_per_epoch * MAX_EPOCHS}")

    best_val_loss = float("inf")

    for epoch in range(1, MAX_EPOCHS + 1):
        model.train()
        running_loss = 0.0
        batch_count = 0

        for x, y, mask in epoch_batches(train_encoded):
            _, loss = model(x, y, mask)

            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()

            running_loss += loss.item()
            batch_count += 1

        if epoch % EVALUATE_EVERY_EPOCHS == 0 or epoch == 1 or epoch == MAX_EPOCHS:
            train_loss = evaluate(train_encoded, model)
            val_loss = evaluate(val_encoded, model)

            print(
                f"Epoch {epoch:03d}/{MAX_EPOCHS} | "
                f"Batch loss: {running_loss / max(batch_count, 1):.4f} | "
                f"Train loss: {train_loss:.4f} | "
                f"Validation loss: {val_loss:.4f}"
            )

            if val_loss < best_val_loss:
                best_val_loss = val_loss
                save_checkpoint(
                    "shivai_best_model.pth",
                    model,
                    train_loss,
                    val_loss,
                )
                print("  Saved new best validation checkpoint.")

    final_train_loss = evaluate(train_encoded, model)
    final_val_loss = evaluate(val_encoded, model)

    # This is the checkpoint used by the existing model.generate module.
    save_checkpoint(
        "shivai_model.pth",
        model,
        final_train_loss,
        final_val_loss,
    )

    print("\nTraining completed.")
    print(f"Final training loss: {final_train_loss:.6f}")
    print(f"Final validation loss: {final_val_loss:.6f}")
    print("Final model saved as shivai_model.pth")
    print("Best validation model saved as shivai_best_model.pth")


if __name__ == "__main__":
    main()
