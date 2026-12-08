"""A ready-trained open-source AI model for questions nothing else can answer.

Model: Qwen2.5-0.5B-Instruct (Apache 2.0, by Alibaba Cloud), downloaded free
from Hugging Face on first use; no API key. Two ways to run it:

- llama.cpp (llama-cpp-python) with the 4-bit GGUF file (~400 MB of memory):
  used online (Streamlit Cloud).
- PyTorch + transformers with the full model (~2 GB of memory): used on PCs
  where llama.cpp's DLL is blocked.

Turn it off with SHIVAI_AI=off (environment or Streamlit secrets). Tests set
SHIVAI_OFFLINE, which also turns it off.
"""

import os
import re
import threading

REPO = "Qwen/Qwen2.5-0.5B-Instruct"
GGUF_REPO = "Qwen/Qwen2.5-0.5B-Instruct-GGUF"
GGUF_FILE = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
MAX_TOKENS = 300
HISTORY_MESSAGES = 4   # earlier messages sent along, so follow-ups make sense
HISTORY_CHARS = 600    # per message

SYSTEM_PROMPT = (
    "You are ShivAI, a friendly and helpful assistant. Answer clearly and briefly, "
    "using Markdown when it helps (lists, code blocks). If you are not sure or don't "
    "know something (for example personal or local details), say so honestly "
    "instead of guessing."
)

# Requests to write or create something: an encyclopedia can't do these
_TASK = re.compile(
    r"^(please |can you |could you |pls |plz )?(write|compose|create|generate|draft|translate|"
    r"rewrite|rephrase|paraphrase|summari[sz]e|suggest|recommend|brainstorm|plan|make (me )?a|"
    r"give me (some |a few )?(ideas|tips|suggestions|examples|names|a list|advice)|"
    r"help me (write|plan|with)|explain .+ (to|like|for) (a|an|me|i'?m|im|kids?|children|beginners?)\b|"
    r"tell me a (joke|story)|"
    r"what should i)\b",
    re.IGNORECASE)

# Follow-ups to the AI's previous answer ("make it shorter", "now in hindi")
_CONTINUE = re.compile(
    r"^(make it|make that|now |again|another|one more|shorter|longer|simpler|continue|go on|"
    r"translate (it|this|that)|in (hindi|english|simple words|short|detail)|"
    r"explain (it|that|this|more)|more (details|detail|examples)|"
    r"can you (make|explain|add|change|shorten|expand)|change (it|the)|add )",
    re.IGNORECASE)

_lock = threading.Lock()
_backend = None      # ("llama", Llama) or ("transformers", (tokenizer, model)) or ("none", reason)


def enabled():
    if os.environ.get("SHIVAI_OFFLINE"):
        return False
    setting = os.environ.get("SHIVAI_AI")
    if setting is None:
        try:
            import streamlit as st

            setting = st.secrets.get("SHIVAI_AI")
        except Exception:  # no secrets file
            setting = None
    return str(setting if setting is not None else "on").strip().lower() not in ("off", "0", "false", "no")


def is_task_request(question):
    """True for "write a poem about rain", "give me ideas for ...", "translate ..."."""
    return bool(_TASK.search(question.strip()))


def is_continuation(question):
    """True for "make it shorter", "now in hindi" (after an AI answer)."""
    return bool(_CONTINUE.search(question.strip()))


def _load():
    """Load the model once (the first call takes a while: download + load)."""
    global _backend
    with _lock:
        if _backend is not None:
            return _backend
        errors = []
        try:
            from huggingface_hub import hf_hub_download
            from llama_cpp import Llama

            path = hf_hub_download(GGUF_REPO, GGUF_FILE)
            threads = max(1, min(4, os.cpu_count() or 1))
            _backend = ("llama", Llama(model_path=path, n_ctx=2048, n_threads=threads, verbose=False))
            return _backend
        except Exception as error:  # not installed, or blocked (Windows Application Control)
            errors.append(f"llama.cpp: {type(error).__name__}")
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer

            torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))
            tokenizer = AutoTokenizer.from_pretrained(REPO)
            model = AutoModelForCausalLM.from_pretrained(REPO, dtype=torch.float32, use_kernels=False)
            model.eval()
            _backend = ("transformers", (tokenizer, model))
            return _backend
        except Exception as error:
            errors.append(f"transformers: {type(error).__name__}")
        _backend = ("none", "; ".join(errors))
        return _backend


def available():
    """True if the model can run here (loads it on first call)."""
    return enabled() and _load()[0] != "none"


def build_messages(question, history=()):
    """Chat messages for the model: instructions, recent conversation, question.
    history: earlier (role, text) pairs, oldest first."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for role, text in list(history)[-HISTORY_MESSAGES:]:
        if role in ("user", "assistant") and text:
            messages.append({"role": role, "content": _shorten(text)})
    messages.append({"role": "user", "content": question})
    return messages


def _shorten(text):
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)          # pictures
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)      # links -> their text
    text = text.strip()
    return text if len(text) <= HISTORY_CHARS else text[:HISTORY_CHARS].rsplit(" ", 1)[0] + " …"


def answer(question, history=()):
    """The model's answer, or None if the model isn't available."""
    if not enabled():
        return None
    kind, engine = _load()
    if kind == "none":
        return None
    messages = build_messages(question, history)
    with _lock:  # one answer at a time: the model isn't thread-safe
        if kind == "llama":
            result = engine.create_chat_completion(messages=messages, max_tokens=MAX_TOKENS,
                                                   temperature=0.3, repeat_penalty=1.1)
            text = result["choices"][0]["message"]["content"]
        else:
            text = _generate_transformers(engine, messages)
    return clean(text)


def _generate_transformers(engine, messages):
    import torch

    tokenizer, model = engine
    inputs = tokenizer.apply_chat_template(messages, add_generation_prompt=True,
                                           return_tensors="pt", return_dict=True)
    with torch.no_grad():
        output = model.generate(**inputs, max_new_tokens=MAX_TOKENS, do_sample=False,
                                repetition_penalty=1.1)
    return tokenizer.decode(output[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)


def clean(text):
    """Tidy the model's output; None if it is empty."""
    text = (text or "").strip()
    # An answer cut off by the length limit: end at the last full sentence
    if text and text[-1] not in ".!?)`\"'*:" and text.count("```") % 2 == 0:
        cut = max(text.rfind(". "), text.rfind(".\n"), text.rfind("!"), text.rfind("?"))
        if cut > len(text) // 2:
            text = text[:cut + 1]
    if text.count("```") % 2:
        text += "\n```"
    return text or None
