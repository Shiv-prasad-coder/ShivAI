
import torch

from model.data_loader import train_encoded, val_encoded
from model.transformer import ShivAI, BLOCK_SIZE

# Load the saved model
checkpoint = torch.load(
    "shivai_model.pth",
    map_location="cpu",
    weights_only=True
)

model = ShivAI(checkpoint["vocab_size"])
model.load_state_dict(checkpoint["model_state_dict"])
model.eval()


def evaluate(dataset):
    total_loss = 0.0
    total_tokens = 0

    with torch.no_grad():
        for tokens, mask in dataset:

            # Respect the model's context window
            tokens = tokens[:BLOCK_SIZE + 1]
            mask = mask[:BLOCK_SIZE + 1]

            x = tokens[:-1].unsqueeze(0)
            y = tokens[1:].unsqueeze(0)
            loss_mask = mask[1:].unsqueeze(0)

            if loss_mask.any():
                _, loss = model(x, y, loss_mask)

                count = loss_mask.sum().item()
                total_loss += loss.item() * count
                total_tokens += count

    return total_loss / total_tokens


print(
    "Full training assistant-token loss:",
    evaluate(train_encoded)
)

print(
    "Full validation assistant-token loss:",
    evaluate(val_encoded)
)
