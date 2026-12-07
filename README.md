# ShivAI

A chatbot built from scratch, without any external AI service or API key.

- **Knowledge base:** answers by finding the closest of 8,000+ question/answer pairs (TF-IDF search with typo correction).
- **Skills:** arithmetic and the current date/time.
- **Files:** reads PDF, Word, text, code and CSV files, then summarizes them and answers questions with the most relevant sentences.
- **Images:** reports size, main colors, brightness and camera details.
- **Internet (optional, no keys):** Wikipedia answers, picture search (Openverse / Wikimedia Commons), weather (Open-Meteo), definitions (Free Dictionary API).
- **Conversation memory:** follow-ups such as "when was he born?" are answered from the current topic's Wikipedia article.
- **Feedback:** 👍/👎 on every answer, with suggested corrections. Set `admin_password` in Streamlit secrets to see them and export new knowledge (`python -m model.feedback --export` locally).
- **Voice:** speak questions (offline speech recognition with [Vosk](https://alphacephei.com/vosk/); the ~40 MB model downloads on first use) and have answers read aloud by the browser.
- **Neural model:** a small GPT-style Transformer trained from scratch in PyTorch (`model/`). It is experimental; the chat app does not depend on it.

## Run locally

```powershell
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python -m streamlit run app.py
```

## Train the neural model (optional)

```powershell
venv\Scripts\python -m pip install -r requirements-train.txt
venv\Scripts\python -m model.train
```

## Add knowledge

Put conversations in a text file in this format, then merge them:

```
<|user|>
What is ShivAI?
<|assistant|>
ShivAI is a chatbot built from scratch.
<|end|>
```

```powershell
venv\Scripts\python merge_dataset.py dataset/your_file.txt
```

## Project layout

| Path | Purpose |
|---|---|
| `app.py` | Streamlit chat interface |
| `model/retrieval.py` | TF-IDF knowledge-base search |
| `model/skills.py` | Math and date/time |
| `model/documents.py` | File reading and question answering |
| `model/images.py` | Image analysis |
| `model/transformer.py`, `train.py`, `generate.py` | Neural model |
| `dataset/formatted_conversations.txt` | The knowledge base |

## Data credits

`dataset/dolly_conversations.txt` (also merged into `formatted_conversations.txt`) is a filtered subset of
[databricks-dolly-15k](https://huggingface.co/datasets/databricks/databricks-dolly-15k)
by Databricks, Inc., licensed under
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
Those files are shared under the same license.
