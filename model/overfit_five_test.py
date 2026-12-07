
import random
import torch

from model.transformer import ShivAI
from model.data_loader import train_encoded, train_conversations, tokenizer

torch.manual_seed(42)
random.seed(42)

# Select five training conversations
dataset = train_encoded[:5]

model = ShivAI(tokenizer.vocab_size)
optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)


def prepare(index):
    tokens, mask = dataset[index]

    tokens = tokens[:257]
    mask = mask[:257]

    x = tokens[:-1].unsqueeze(0)
    y = tokens[1:].unsqueeze(0)
    loss_mask = mask[1:].unsqueeze(0)

    return x, y, loss_mask


def evaluate():
    model.eval()
    losses = []

    with torch.no_grad():
        for i in range(len(dataset)):
            x, y, mask = prepare(i)
            _, loss = model(x, y, mask)
            losses.append(loss.item())

    model.train()
    return sum(losses) / len(losses)


print("Training on five conversations...")

for step in range(3001):

    index = random.randrange(len(dataset))
    x, y, mask = prepare(index)

    model.train()

    _, loss = model(x, y, mask)

    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    optimizer.step()

    if step % 500 == 0:
        print(f"Step {step}: Average loss = {evaluate():.4f}")


print("\nFinal average loss:", evaluate())


# Test generation on the first conversation
conversation = train_conversations[0]
prompt = conversation.split("<|assistant|>")[0] + "<|assistant|>\n"

context = torch.tensor(
    [tokenizer.encode(prompt)],
    dtype=torch.long
)

model.eval()

with torch.no_grad():
    for _ in range(100):
        logits, _ = model(context[:, -256:])
        next_token = torch.argmax(logits[:, -1, :], dim=-1, keepdim=True)

        context = torch.cat((context, next_token), dim=1)

        if next_token.item() == tokenizer.special_token_to_id["<|end|>"]:
            break

print("\nOriginal conversation:")
print(conversation)

print("\nGenerated conversation:")
print(tokenizer.decode(context[0].tolist()))
