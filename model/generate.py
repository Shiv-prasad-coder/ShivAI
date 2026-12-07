
import functools

# PyTorch is imported only when the neural model is used, so the chat app
# (retrieval + skills) can be deployed without installing it.
from model.tokenizer import Tokenizer
from model.retrieval import Retriever
from model.skills import skill_answer

# Retrieval thresholds (cosine similarity, 0..1)
CONFIDENT_MATCH = 0.75   # answer straight from the dataset
PARTIAL_MATCH = 0.50     # answer from the dataset, but flag the uncertainty

retriever = Retriever()

model = None
tokenizer = None


def load_model():
    """Load the neural model on first use.

    The chat app answers from retrieval, so it never needs this. Loading
    lazily means editing the dataset can't break the app at startup.
    """
    global model, tokenizer

    if model is not None:
        return

    import torch
    from model.transformer import ShivAI

    with open(
        "dataset/formatted_conversations.txt",
        "r",
        encoding="utf-8"
    ) as file:
        text = file.read()

    # Final (memorized) checkpoint: with this little data the best-validation
    # checkpoint is undertrained and outputs gibberish.
    checkpoint = torch.load(
        "shivai_last_model.pth",
        map_location="cpu",
        weights_only=True
    )

    # Rebuild tokenizer from the saved merges (no slow BPE retraining)
    loaded_tokenizer = Tokenizer.from_merges(text, checkpoint["merges"])

    if loaded_tokenizer.vocab_size != checkpoint["vocab_size"]:
        raise RuntimeError(
            "Dataset no longer matches the checkpoint vocabulary. "
            "Retrain with: python -m model.train"
        )

    loaded_model = ShivAI(vocab_size=checkpoint["vocab_size"])
    loaded_model.load_state_dict(checkpoint["model_state_dict"])
    loaded_model.eval()

    model, tokenizer = loaded_model, loaded_tokenizer


def _no_grad(function):
    """Like @torch.no_grad(), but imports torch only when called."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        import torch

        with torch.no_grad():
            return function(*args, **kwargs)

    return wrapper


@_no_grad
def generate(prompt, max_new_tokens=100, temperature=0.8, top_k=10):
    import torch
    from model.transformer import BLOCK_SIZE

    load_model()

    context = torch.tensor(
        [tokenizer.encode(prompt)],
        dtype=torch.long
    )

    for _ in range(max_new_tokens):

        context_input = context[:, -BLOCK_SIZE:]

        logits, loss = model(context_input)

        logits = logits[:, -1, :]
        logits = logits / temperature

        values, indices = torch.topk(logits, top_k)

        filtered_logits = torch.full_like(
            logits,
            float("-inf")
        )

        filtered_logits.scatter_(1, indices, values)

        probabilities = torch.softmax(
            filtered_logits,
            dim=-1
        )

        next_token = torch.multinomial(
            probabilities,
            num_samples=1
        )

        context = torch.cat(
            (context, next_token),
            dim=1
        )

        # Stop when the assistant finishes its response
        if next_token.item() == tokenizer.special_token_to_id["<|end|>"]:
            break

    return tokenizer.decode(context[0].tolist())


def model_answer(question, max_new_tokens=100, temperature=0.2, top_k=1):
    """Ask the neural model directly (wraps the question in the chat format)."""
    load_model()

    # Drop characters the tokenizer has never seen (they would raise an error)
    question = "".join(
        ch for ch in question.strip()
        if ch in tokenizer.token_to_id or ch.isspace()
    )

    prompt = f"<|user|>\n{question}\n<|assistant|>\n"
    output = generate(prompt, max_new_tokens, temperature, top_k)

    return output[len(prompt):].replace("<|end|>", "").strip()


def respond(question, max_new_tokens=100):
    """Hybrid answer: dataset retrieval first, neural model as fallback.

    Returns (answer, source) where source is "skill", "dataset",
    "dataset-partial" or "unknown".
    """
    # Math and date/time questions can't come from a fixed dataset
    skill = skill_answer(question)
    if skill:
        return skill, "skill"

    score, matched_question, answer = retriever.search(question)[0]

    if score >= CONFIDENT_MATCH:
        return answer, "dataset"

    # A partial match must share a real word, not just similar letters
    # ("asdf" shouldn't match a question about "classification")
    if score >= PARTIAL_MATCH and retriever.shares_word(question, matched_question):
        return (
            f'I am not completely sure, but here is what I know about '
            f'"{matched_question}":\n{answer}',
            "dataset-partial",
        )

    # No good dataset match: the neural model would only make something up,
    # so say so honestly. (model_answer() is still available for experiments.)
    return (
        "I don't know about that yet. I can answer questions about the "
        "topics I was trained on, like programming, databases and "
        "machine learning.",
        "unknown",
    )


def chat(question, max_new_tokens=100):
    return respond(question, max_new_tokens)[0]


if __name__ == "__main__":
    import sys

    questions = sys.argv[1:] or [
        "What is connection pooling?",
        "what is pyhton",
        "what are the benefits of docker containers",
        "what is the capital of france",
        "how do I sort a dictionary by value",
    ]

    for question in questions:
        answer, source = respond(question)
        print(f"\nQ: {question}\n[{source}] {answer}")
        print(f"[raw model] {model_answer(question)}")