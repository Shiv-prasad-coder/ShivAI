
import torch
import torch.nn as nn
import torch.nn.functional as F


# Model configuration
BATCH_SIZE = 16
BLOCK_SIZE = 256
EMBEDDING_SIZE = 192
NUM_HEADS = 6
NUM_LAYERS = 4
DROPOUT = 0.2


class SelfAttentionHead(nn.Module):
    def __init__(self, head_size):
        super().__init__()

        self.key = nn.Linear(EMBEDDING_SIZE, head_size, bias=False)
        self.query = nn.Linear(EMBEDDING_SIZE, head_size, bias=False)
        self.value = nn.Linear(EMBEDDING_SIZE, head_size, bias=False)

        self.dropout = nn.Dropout(DROPOUT)

        self.register_buffer(
            "tril",
            torch.tril(torch.ones(BLOCK_SIZE, BLOCK_SIZE))
        )

    def forward(self, x):
        batch, sequence, channels = x.shape

        key = self.key(x)
        query = self.query(x)
        value = self.value(x)

        scores = query @ key.transpose(-2, -1)
        scores = scores * (key.shape[-1] ** -0.5)

        scores = scores.masked_fill(
            self.tril[:sequence, :sequence] == 0,
            float("-inf")
        )

        attention = F.softmax(scores, dim=-1)
        attention = self.dropout(attention)

        return attention @ value


class MultiHeadAttention(nn.Module):
    def __init__(self):
        super().__init__()

        head_size = EMBEDDING_SIZE // NUM_HEADS

        self.heads = nn.ModuleList([
            SelfAttentionHead(head_size)
            for _ in range(NUM_HEADS)
        ])

        self.projection = nn.Linear(EMBEDDING_SIZE, EMBEDDING_SIZE)
        self.dropout = nn.Dropout(DROPOUT)

    def forward(self, x):
        output = torch.cat(
            [head(x) for head in self.heads],
            dim=-1
        )

        return self.dropout(self.projection(output))


class FeedForward(nn.Module):
    def __init__(self):
        super().__init__()

        self.network = nn.Sequential(
            nn.Linear(EMBEDDING_SIZE, 4 * EMBEDDING_SIZE),
            nn.ReLU(),
            nn.Linear(4 * EMBEDDING_SIZE, EMBEDDING_SIZE),
            nn.Dropout(DROPOUT)
        )

    def forward(self, x):
        return self.network(x)


class TransformerBlock(nn.Module):
    def __init__(self):
        super().__init__()

        self.attention = MultiHeadAttention()
        self.feed_forward = FeedForward()

        self.norm1 = nn.LayerNorm(EMBEDDING_SIZE)
        self.norm2 = nn.LayerNorm(EMBEDDING_SIZE)

    def forward(self, x):
        x = x + self.attention(self.norm1(x))
        x = x + self.feed_forward(self.norm2(x))
        return x


class ShivAI(nn.Module):
    def __init__(self, vocab_size):
        super().__init__()

        self.token_embedding = nn.Embedding(
            vocab_size, EMBEDDING_SIZE
        )

        self.position_embedding = nn.Embedding(
            BLOCK_SIZE, EMBEDDING_SIZE
        )

        self.blocks = nn.Sequential(
            *[TransformerBlock() for _ in range(NUM_LAYERS)]
        )

        self.final_norm = nn.LayerNorm(EMBEDDING_SIZE)

        self.output_layer = nn.Linear(
            EMBEDDING_SIZE, vocab_size
        )

    def forward(self, index, targets=None, loss_mask=None):
        batch, sequence = index.shape

        token_emb = self.token_embedding(index)

        positions = torch.arange(
            sequence, device=index.device
        )

        position_emb = self.position_embedding(positions)

        x = token_emb + position_emb

        x = self.blocks(x)
        x = self.final_norm(x)

        logits = self.output_layer(x)

        loss = None

        if targets is not None:
            batch, sequence, vocab = logits.shape

            flat_logits = logits.reshape(
                batch * sequence, vocab
            )

            flat_targets = targets.reshape(
                batch * sequence
            )

            token_losses = F.cross_entropy(
                flat_logits,
                flat_targets,
                reduction="none"
            )

            if loss_mask is not None:
                flat_mask = loss_mask.reshape(
                    batch * sequence
                ).bool()

                if not flat_mask.any():
                    raise ValueError(
                        "This batch contains no assistant tokens."
                    )

                loss = token_losses[flat_mask].mean()

            else:
                loss = token_losses.mean()

        return logits, loss
