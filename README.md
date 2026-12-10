# ShivAI

[![CI/CD](https://github.com/Shiv-prasad-coder/ShivAI/actions/workflows/tests.yml/badge.svg)](https://github.com/Shiv-prasad-coder/ShivAI/actions/workflows/tests.yml)

A chatbot built from scratch, without any external AI service or API key.

- **Knowledge base:** answers by finding the closest of 8,000+ question/answer pairs (TF-IDF search with typo correction).
- **Skills:** arithmetic, unit conversion ("5 km to miles", "100 f to c") and the current date/time.
- **Files:** reads PDF, Word, text, code and CSV files, then summarizes them and answers questions with the most relevant sentences.
- **Images:** reports size, main colors, brightness and camera details.
- **Internet (optional, no keys):** Wikipedia answers, coding answers (Stack Overflow), picture search (Openverse / Wikimedia Commons), weather (Open-Meteo), definitions (Free Dictionary API), exchange rates (Frankfurter), news (Google News).
- **Conversation memory:** follow-ups such as "when was he born?" are answered from the current topic's Wikipedia article.
- **Feedback:** 👍/👎 on every answer, with suggested corrections, saved in the database. Set `admin_password` in Streamlit secrets to see them in the admin panel and export new knowledge (`python -m model.feedback --export` locally).
- **Voice:** speak questions (offline speech recognition with [Vosk](https://alphacephei.com/vosk/); the ~40 MB model downloads on first use) and have answers read aloud by the browser.
- **Ready-trained AI (no key):** questions nothing above can answer, writing tasks ("write a poem about rain", "give me ideas for…") and how-to questions go to [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct) (Apache 2.0), a free open-source model that runs inside ShivAI. Its answers are marked "🤖 AI-generated · may be wrong". Set `SHIVAI_AI = "off"` in secrets to turn it off.
- **Neural model:** a small GPT-style Transformer trained from scratch in PyTorch (`model/`). It is experimental; the chat app does not depend on it.

## Accounts and saved chats

Login is optional: guests can chat, and logged-in users get their chats saved
(sidebar → **💬 Your chats**). Passwords are stored only as salted PBKDF2 hashes;
five wrong passwords lock an account for 15 minutes.

- **On your PC** accounts are stored in `data/shivai.db` (SQLite, created automatically).
- **Online**, Streamlit Cloud deletes local files on every restart, so use a free
  Postgres database ([Neon](https://neon.tech) or [Supabase](https://supabase.com)):
  create a project, copy its connection string, and add it in your app's
  **Settings → Secrets**:

  ```toml
  DATABASE_URL = "postgresql://user:password@host/dbname?sslmode=require"
  ```

### Email (verification codes and forgot password)

Sign-up needs a verified email, and "Forgot password" emails a 6-digit code.
ShivAI sends these through Gmail:

1. On the Gmail account that will send the emails, turn on **2-Step Verification**
   (myaccount.google.com → Security).
2. Create an **App Password** (myaccount.google.com/apppasswords), name it "ShivAI",
   and copy the 16-letter password.
3. Add to Streamlit secrets (and to `.streamlit/secrets.toml` on your PC):

   ```toml
   SMTP_USER = "yourname@gmail.com"
   SMTP_PASSWORD = "abcd efgh ijkl mnop"
   ```

To try things on your PC without sending email, put `EMAIL_DEV_MODE = true` in
`.streamlit/secrets.toml`: codes are then shown on screen. **Never** set it on the
public site.

Codes expire after 10 minutes, allow 5 wrong tries, can be re-sent after 60 seconds
(at most 5 per hour), and are stored only as hashes. "Forgot password" never reveals
whether an account exists. Accounts created before email was required are asked to
add and verify an email at their next login.

## Tests

All tests run automatically on GitHub for every push, as the first stage of the
CI/CD pipeline (see the **Actions** tab; the badge at the top shows the latest
result). To run them yourself:

```powershell
$env:SHIVAI_OFFLINE = "1"   # don't depend on live websites
venv\Scripts\python test_picture_requests.py
venv\Scripts\python test_normalize.py
venv\Scripts\python test_code_explainer.py
venv\Scripts\python -m unittest test_live test_units test_stackoverflow test_suggestions test_knowledge test_feedback test_reliability
venv\Scripts\python -m unittest test_auth test_email_codes test_sessions test_auth_ui
venv\Scripts\python -m unittest test_llm
```

| Suite | Covers |
|---|---|
| `test_picture_requests.py` | 250+ ways of asking for pictures |
| `test_normalize.py` | Chat-speak, greeting typos, Hinglish |
| `test_code_explainer.py` | Code detection and explanations |
| `test_live.py` | Currency, news, world time, local time |
| `test_units.py` | Unit conversion |
| `test_stackoverflow.py` | Coding answers from Stack Overflow |
| `test_suggestions.py` | Follow-up buttons and Wikipedia look-ups |
| `test_knowledge.py` | Unanswered questions and the admin panel |
| `test_feedback.py` | 👍/👎 ratings saved in the database |
| `test_reliability.py` | Keeps working when the network or database has a problem |
| `test_auth.py`, `test_email_codes.py`, `test_sessions.py` | Accounts, email codes, password reset, "remember me" |
| `test_auth_ui.py` | Log in, sign up and chat history in the real app |
| `test_llm.py` | The ready-trained AI model and which questions go to it |

## Docker, Kubernetes and CI/CD

Every push runs the pipeline on GitHub (`.github/workflows/tests.yml`):
**tests → build the Docker image →** on `main`, publish it as
`ghcr.io/shiv-prasad-coder/shivai:latest`.

| File | Purpose |
|---|---|
| `Dockerfile` | The image (runs as a normal user, with a health check) |
| `docker-compose.yml` | ShivAI + a Postgres database on one machine |
| `deploy/k8s.yaml` | Kubernetes: 2 replicas behind a Service |

**Docker** (Docker Engine is free; on Windows it runs in WSL):

```bash
docker compose up -d --build                              # http://localhost:8501
docker run -p 8501:8501 ghcr.io/shiv-prasad-coder/shivai:latest   # or the published image
```

**Kubernetes:**

```bash
kubectl create secret generic shivai-secrets \
  --from-literal=DATABASE_URL='postgresql://user:password@host/db?sslmode=require'
kubectl apply -f deploy/k8s.yaml
kubectl port-forward svc/shivai 8501:80                    # http://localhost:8501
```

Replicas share the database (accounts, chats, added answers). Each visitor stays on
one replica (`sessionAffinity: ClientIP`), because Streamlit keeps an open chat in
that replica's memory.

## Run locally

```powershell
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python -m streamlit run app.py
```

### The AI model on your PC

Online, the model runs with llama.cpp (installed by `requirements.txt`). On PCs
where Windows Application Control blocks llama.cpp's DLL, ShivAI uses PyTorch
instead (slower, about 2 GB of memory):

```powershell
venv\Scripts\python -m pip install -r requirements-ai-pc.txt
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

Coding answers are shown live from [Stack Overflow](https://stackoverflow.com) under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), with a link to each
answer and its author. Without an API key, Stack Overflow allows 300 requests a day
per server (2 per answer); answers are cached.
