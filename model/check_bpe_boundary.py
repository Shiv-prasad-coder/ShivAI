
from model.data_loader import train_conversations, tokenizer

conversation = train_conversations[0]

prompt = (
    conversation.split("<|assistant|>")[0]
    + "<|assistant|>\n"
)

full_tokens = tokenizer.encode(conversation + "<|end|>")
prompt_tokens = tokenizer.encode(prompt)

print("Prompt token count:", len(prompt_tokens))
print("Full conversation token count:", len(full_tokens))

print(
    "Prompt matches beginning of training sequence:",
    full_tokens[:len(prompt_tokens)] == prompt_tokens
)

print("\nPrompt tokens:")
print([tokenizer.id_to_token[t] for t in prompt_tokens])

print("\nTraining sequence tokens around answer:")
print([
    tokenizer.id_to_token[t]
    for t in full_tokens[max(0, len(prompt_tokens)-5):len(prompt_tokens)+10]
])
