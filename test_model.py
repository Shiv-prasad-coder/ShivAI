
import torch

from model.transformer import ShivAI, BLOCK_SIZE
from model.tokenizer import Tokenizer
from model.data_loader import train_data

# Create tokenizer
with open("dataset/conversations.txt", "r", encoding="utf-8") as file:
    text = file.read()

tokenizer = Tokenizer(text)

# Get a sample batch
x = train_data[:BLOCK_SIZE].unsqueeze(0)
y = train_data[1:BLOCK_SIZE + 1].unsqueeze(0)

# Create ShivAI
model = ShivAI(vocab_size=len(tokenizer.chars))

# Forward pass
logits, loss = model(x, y)

print("Input shape:", x.shape)
print("Output shape:", logits.shape)
print("Initial loss:", loss.item())
print("Total parameters:", sum(p.numel() for p in model.parameters()))
