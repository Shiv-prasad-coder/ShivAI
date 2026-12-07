
import torch
from model.transformer import ShivAI
from model.data_loader import train_encoded, tokenizer

torch.manual_seed(42)

tokens, mask = train_encoded[0]

tokens = tokens[:257]
mask = mask[:257]

x = tokens[:-1].unsqueeze(0)
y = tokens[1:].unsqueeze(0)
loss_mask = mask[1:].unsqueeze(0)

model = ShivAI(tokenizer.vocab_size)
optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)

print("Starting single-conversation overfit test...")

for step in range(1001):
    model.train()

    _, loss = model(x, y, loss_mask)

    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    optimizer.step()

    if step % 100 == 0:
        print(f"Step {step}: Loss = {loss.item():.4f}")

model.eval()

with torch.no_grad():
    _, final_loss = model(x, y, loss_mask)

print("\nFinal single-conversation loss:", final_loss.item())

# Test generation on the memorized conversation
from model.data_loader import train_conversations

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

        context = torch.cat([context, next_token], dim=1)

        if next_token.item() == tokenizer.special_token_to_id["<|end|>"]:
            break

print("\nOriginal conversation:")
print(conversation)

print("\nGenerated conversation:")
print(tokenizer.decode(context[0].tolist()))