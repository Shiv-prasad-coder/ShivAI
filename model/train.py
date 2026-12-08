"""Epoch-based ShivAI training with validation-based early stopping.

Run from the project root:
    python -m model.train            # start from scratch
    python -m model.train --resume   # continue from shivai_best_model.pth

Uses the existing tokenizer, data loader, and Transformer architecture.
Saves the best validation checkpoint as shivai_model.pth (the file used by
model.generate), and preserves the last epoch separately as shivai_last_model.pth.

--resume reuses the checkpoint's vocabulary (skipping the slow tokenizer
build), continues counting epochs where it stopped, and only overwrites the
best checkpoint when validation loss beats the saved one.
"""

import argparse
import math
import os
import random
import re
import shutil
from pathlib import Path

import torch

parser = argparse.ArgumentParser(description="Train the ShivAI model.")
parser.add_argument("--resume", nargs="?", const="shivai_best_model.pth", default=None,
                    metavar="CHECKPOINT", help="continue training from a checkpoint "
                                               "(default: shivai_best_model.pth)")
parser.add_argument("--start-epoch", type=int, default=None,
                    help="epoch number to continue from (read from the checkpoint or "
                         "train_log.txt when not given)")
ARGS, _ = parser.parse_known_args()
if ARGS.resume:
    # Must be set before importing the data loader, which builds the tokenizer
    os.environ["SHIVAI_RESUME_FROM"] = ARGS.resume

from model.transformer import (  # noqa: E402
    ShivAI, BLOCK_SIZE, BATCH_SIZE, EMBEDDING_SIZE, NUM_HEADS, NUM_LAYERS
)
from model.data_loader import train_encoded, val_encoded, tokenizer  # noqa: E402


MAX_EPOCHS = 30
LEARNING_RATE = 0.0005
EVALUATE_EVERY_EPOCHS = 1
PATIENCE = 3                 # Stop after 3 evaluations without improvement
MIN_IMPROVEMENT = 0.005     # Ignore tiny validation-loss fluctuations

random.seed(42)
torch.manual_seed(42)


def make_batch(samples):
    prepared = []
    for tokens, token_mask in samples:
        tokens = tokens[: BLOCK_SIZE + 1]
        token_mask = token_mask[: BLOCK_SIZE + 1]
        prepared.append((tokens[:-1], tokens[1:], token_mask[1:]))

    max_length = max(len(x) for x, _, _ in prepared)
    end_id = tokenizer.special_token_to_id["<|end|>"]
    batch_x, batch_y, batch_masks = [], [], []

    for x, y, mask in prepared:
        padding = max_length - len(x)
        if padding:
            pad = torch.full((padding,), end_id, dtype=torch.long)
            pad_mask = torch.zeros(padding, dtype=torch.bool)
            x = torch.cat((x, pad))
            y = torch.cat((y, pad))
            mask = torch.cat((mask, pad_mask))
        batch_x.append(x)
        batch_y.append(y)
        batch_masks.append(mask)

    return torch.stack(batch_x), torch.stack(batch_y), torch.stack(batch_masks)


def epoch_batches(dataset):
    indices = list(range(len(dataset)))
    random.shuffle(indices)
    for start in range(0, len(indices), BATCH_SIZE):
        chosen = indices[start : start + BATCH_SIZE]
        yield make_batch([dataset[i] for i in chosen])


@torch.no_grad()
def evaluate(dataset, model):
    was_training = model.training
    model.eval()
    total_loss = 0.0
    total_tokens = 0

    for tokens, token_mask in dataset:
        tokens = tokens[: BLOCK_SIZE + 1]
        token_mask = token_mask[: BLOCK_SIZE + 1]
        x = tokens[:-1].unsqueeze(0)
        y = tokens[1:].unsqueeze(0)
        loss_mask = token_mask[1:].unsqueeze(0)
        count = int(loss_mask.sum().item())
        if count == 0:
            continue
        _, loss = model(x, y, loss_mask)
        total_loss += loss.item() * count
        total_tokens += count

    if was_training:
        model.train()
    if total_tokens == 0:
        raise RuntimeError("Dataset contains no assistant target tokens.")
    return total_loss / total_tokens


def checkpoint_payload(model, train_loss, val_loss, epoch=None, optimizer=None):
    return {
        "model_state_dict": model.state_dict(),
        "epoch": epoch,
        "optimizer_state_dict": optimizer.state_dict() if optimizer else None,
        "vocab_size": tokenizer.vocab_size,
        "merges": tokenizer.merges,
        "special_tokens": tokenizer.special_tokens,
        "block_size": BLOCK_SIZE,
        "config": {
            "embedding_size": EMBEDDING_SIZE,
            "num_heads": NUM_HEADS,
            "num_layers": NUM_LAYERS,
        },
        "train_loss": train_loss,
        "val_loss": val_loss,
    }


def epoch_from_log(log_path="train_log.txt"):
    """Last epoch whose checkpoint was saved, read from the training log."""
    path = Path(log_path)
    if not path.exists():
        return None
    saved = None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for line, following in zip(lines, lines[1:] + [""]):
        match = re.match(r"Epoch (\d+)/", line)
        if match and "Saved new best" in following:
            saved = int(match.group(1))
    return saved


def main():
    if not train_encoded or not val_encoded:
        raise RuntimeError("Training or validation dataset is empty.")

    model = ShivAI(vocab_size=tokenizer.vocab_size)
    optimizer = torch.optim.AdamW(model.parameters(), lr=LEARNING_RATE)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer, mode="min", factor=0.5, patience=1, min_lr=0.00005
    )

    start_epoch = 1
    best_val = float("inf")
    if ARGS.resume:
        checkpoint = torch.load(ARGS.resume, map_location="cpu", weights_only=True)
        if checkpoint["vocab_size"] != tokenizer.vocab_size:
            raise RuntimeError("The checkpoint's vocabulary doesn't match the dataset. "
                               "Train from scratch instead (without --resume).")
        model.load_state_dict(checkpoint["model_state_dict"])
        if checkpoint.get("optimizer_state_dict"):
            optimizer.load_state_dict(checkpoint["optimizer_state_dict"])
        finished = ARGS.start_epoch or checkpoint.get("epoch") or epoch_from_log()
        if not finished:
            raise RuntimeError("Can't tell which epoch the checkpoint is from. "
                               "Pass it with --start-epoch N.")
        start_epoch = finished + 1
        best_val = checkpoint["val_loss"]
        # A different shuffle order than the first run's early epochs
        random.seed(42 + start_epoch)
        torch.manual_seed(42 + start_epoch)
        print(f"Resuming from {ARGS.resume}: epoch {finished} done, "
              f"best validation loss {best_val:.4f}")

    # Measuring loss on every training conversation is slow on a big dataset;
    # a fixed random sample gives the same picture.
    train_sample = random.sample(train_encoded, min(500, len(train_encoded)))

    steps_per_epoch = math.ceil(len(train_encoded) / BATCH_SIZE)
    print("Starting ShivAI training with early stopping...")
    print(f"Training conversations: {len(train_encoded)}")
    print(f"Validation conversations: {len(val_encoded)}")
    print(f"Vocabulary size: {tokenizer.vocab_size}")
    print(f"Model parameters: {sum(p.numel() for p in model.parameters()):,}")
    print(f"Batch size: {BATCH_SIZE}")
    print(f"Steps per epoch: {steps_per_epoch}")
    print(f"Maximum epochs: {MAX_EPOCHS}; early-stop patience: {PATIENCE} evaluations")

    best_epoch = start_epoch - 1
    evaluations_without_improvement = 0
    epoch = best_epoch

    for epoch in range(start_epoch, MAX_EPOCHS + 1):
        model.train()
        running_loss = 0.0
        batches = 0

        for x, y, mask in epoch_batches(train_encoded):
            _, loss = model(x, y, mask)
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            running_loss += loss.item()
            batches += 1

        should_evaluate = (
            epoch % EVALUATE_EVERY_EPOCHS == 0 or epoch == 1
        )
        if not should_evaluate:
            continue

        train_loss = evaluate(train_sample, model)
        val_loss = evaluate(val_encoded, model)
        scheduler.step(val_loss)
        current_lr = optimizer.param_groups[0]["lr"]

        print(
            f"Epoch {epoch:03d}/{MAX_EPOCHS} | "
            f"Batch loss: {running_loss / max(batches, 1):.4f} | "
            f"Train loss: {train_loss:.4f} | "
            f"Validation loss: {val_loss:.4f} | LR: {current_lr:.6f}"
        )

        if val_loss < best_val - MIN_IMPROVEMENT:
            best_val = val_loss
            best_epoch = epoch
            evaluations_without_improvement = 0
            torch.save(
                checkpoint_payload(model, train_loss, val_loss, epoch, optimizer),
                "shivai_best_model.pth",
            )
            print("  Saved new best validation checkpoint.")
        else:
            evaluations_without_improvement += 1
            print(
                "  No meaningful validation improvement: "
                f"{evaluations_without_improvement}/{PATIENCE}"
            )

        if evaluations_without_improvement >= PATIENCE:
            print("Early stopping: validation loss has stopped improving.")
            break

    last_train = evaluate(train_sample, model)
    last_val = evaluate(val_encoded, model)
    torch.save(
        checkpoint_payload(model, last_train, last_val, epoch, optimizer),
        "shivai_last_model.pth",
    )

    if best_epoch == 0:
        # Fallback for a run where the first evaluation never produced a usable best file.
        torch.save(
            checkpoint_payload(model, last_train, last_val),
            "shivai_best_model.pth",
        )
        best_val = last_val
        best_epoch = epoch

    # Keep the existing generation command pointed at the best validation model.
    shutil.copy2("shivai_best_model.pth", "shivai_model.pth")

    print("\nTraining completed.")
    print(f"Best epoch: {best_epoch}")
    print(f"Best validation loss: {best_val:.6f}")
    print(f"Last epoch training loss: {last_train:.6f}")
    print(f"Last epoch validation loss: {last_val:.6f}")
    print("Best model saved as shivai_model.pth and shivai_best_model.pth")
    print("Last model saved as shivai_last_model.pth")


if __name__ == "__main__":
    main()
