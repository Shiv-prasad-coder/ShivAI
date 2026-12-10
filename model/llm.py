"""A ready-trained open-source AI model for questions nothing else can answer.

Model: Qwen2.5-0.5B-Instruct (Apache 2.0, by Alibaba Cloud), downloaded free
from Hugging Face on first use; no API key. Two ways to run it:

- llama.cpp (llama-cpp-python) with the 4-bit GGUF file (~400 MB of memory):
  used online (Streamlit Cloud).
- PyTorch + transformers with the full model (~2 GB of memory): used on PCs
  where llama.cpp's DLL is blocked.

Turn it off with SHIVAI_AI=off (environment or Streamlit secrets). Tests set
SHIVAI_OFFLINE, which also turns it off.

It also protects the site by itself, so it never stops other users:
- It loads in the background when the site starts, and only with enough
  free memory; each answer also needs some free memory.
- If the site stops while the AI is loading or answering (e.g. out of
  memory), the next start notices and keeps the AI off for 1 hour, then
  6 hours, then a day if it keeps happening. Then it tries again by itself.
- Answers stop after ANSWER_SECONDS; nobody waits more than QUEUE_SECONDS
  behind another user's answer.
- After MAX_ERRORS errors in a row it rests for an hour.
When the AI can't answer, ShivAI simply answers as it did without it.
"""

import atexit
import json
import os
import re
import socket
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = "Qwen/Qwen2.5-0.5B-Instruct"
GGUF_REPO = "Qwen/Qwen2.5-0.5B-Instruct-GGUF"
GGUF_FILE = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
MAX_TOKENS = 300
HISTORY_MESSAGES = 4   # earlier messages sent along, so follow-ups make sense
HISTORY_CHARS = 600    # per message

LOAD_NEEDS_MB = 700        # free memory needed to load the model
ANSWER_NEEDS_MB = 200      # ... and to write an answer
ANSWER_SECONDS = 45        # an answer stops after this long
QUEUE_SECONDS = 20         # longest wait behind another user's answer
LOAD_WAIT_SECONDS = 30     # longest wait for a model that is still loading
COOLDOWNS = [3600, 6 * 3600, 24 * 3600]   # rest after the 1st, 2nd, 3rd+ crash
CRASH_MEMORY_SECONDS = 24 * 3600         # crashes older than this are forgotten
MAX_ERRORS = 3
ERROR_REST_SECONDS = 3600
RETRY_LOAD_SECONDS = 600   # try loading again this long after it failed (e.g. a download error)
# The model reads at most 2048 tokens: instructions + earlier messages
# (up to HISTORY_MESSAGES * HISTORY_CHARS) + the question + MAX_TOKENS of answer.
# Longer questions are left to the rest of ShivAI instead of failing.
MAX_QUESTION_CHARS = 2000
# Name of the saved health record. With several replicas sharing one database
# each needs its own (else one replica's "busy" looks like a crash to the
# others): SHIVAI_INSTANCE=hostname uses the container's name.
_INSTANCE = os.environ.get("SHIVAI_INSTANCE", "").strip()
if _INSTANCE.lower() == "hostname":
    _INSTANCE = socket.gethostname()
HEALTH = f"ai_health:{_INSTANCE}" if _INSTANCE else "ai_health"
_HEALTH_FILE = Path(tempfile.gettempdir()) / "shivai_ai_health.json"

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

_load_lock = threading.Lock()    # one model load at a time
_run_lock = threading.Lock()     # one answer at a time: the model isn't thread-safe
_start_lock = threading.Lock()
_backend = None      # ("llama", Llama) or ("transformers", (tokenizer, model)) or ("none", reason)
_loader = None       # the background loading thread
_store = None        # where the health record is kept (the database), else a file
_crash_checked = False
_errors_in_row = 0
_failed_at = 0.0     # when loading last failed
_busy_here = False   # this process set the "busy" marker (cleared on a normal shutdown)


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


# ------------------------------------------------------------------ health --

def _read_health():
    if _store is not None:
        try:
            return _store.get_state(HEALTH, {}) or {}
        except Exception:
            pass
    try:
        return json.loads(_HEALTH_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _write_health(health):
    if _store is not None:
        try:
            _store.set_state(HEALTH, health)
            return
        except Exception:
            pass
    try:
        _HEALTH_FILE.write_text(json.dumps(health))
    except OSError:
        pass


def _update_health(**changes):
    health = _read_health()
    health.update(changes)
    _write_health(health)
    return health


def _notice_previous_crash(now=None):
    """If the last run stopped while the AI was busy, rest for a while."""
    now = now or time.time()
    health = _read_health()
    if not health.get("busy_since"):
        return
    crashes = health.get("crashes", 0)
    if now - health.get("last_crash", 0) > CRASH_MEMORY_SECONDS:
        crashes = 0
    crashes += 1
    pause = COOLDOWNS[min(crashes, len(COOLDOWNS)) - 1]
    health.update(busy_since=None, crashes=crashes, last_crash=now, off_until=now + pause,
                  reason=f"the site stopped while the AI was {health.get('busy_with') or 'working'}")
    _write_health(health)


def _record_error(error):
    global _errors_in_row
    _errors_in_row += 1
    if _errors_in_row >= MAX_ERRORS:
        _errors_in_row = 0
        _update_health(off_until=time.time() + ERROR_REST_SECONDS,
                       reason=f"{MAX_ERRORS} errors in a row ({type(error).__name__})")


def free_memory_mb():
    """Free memory in MB (Linux, aware of the container's limit), or None if unknown."""
    values = []
    try:
        with open("/proc/meminfo") as file:
            for line in file:
                if line.startswith("MemAvailable:"):
                    values.append(int(line.split()[1]) / 1024)
    except (OSError, ValueError, IndexError):
        pass
    for folder, limit_name, usage_name, cache_name in (
            ("/sys/fs/cgroup", "memory.max", "memory.current", "inactive_file"),
            ("/sys/fs/cgroup/memory", "memory.limit_in_bytes", "memory.usage_in_bytes",
             "total_inactive_file")):
        try:
            limit = Path(folder, limit_name).read_text().strip()
            usage = int(Path(folder, usage_name).read_text())
        except (OSError, ValueError):
            continue
        if limit == "max" or int(limit) >= 1 << 50:   # no limit set
            break
        cache = 0  # file cache that can be freed doesn't count as used
        try:
            for line in Path(folder, "memory.stat").read_text().splitlines():
                name, _, value = line.partition(" ")
                if name == cache_name:
                    cache = int(value)
        except (OSError, ValueError):
            pass
        values.append((int(limit) - usage + cache) / 2 ** 20)
        break
    return min(values) if values else None


def usable(now=None):
    """(True, "ready"/"loading") if the AI may be used now, else (False, why)."""
    if not enabled():
        return False, "turned off"
    now = now or time.time()
    health = _read_health()
    if health.get("off_until", 0) > now:
        until = datetime.fromtimestamp(health["off_until"], timezone.utc).strftime("%d %b %H:%M UTC")
        return False, f"resting until {until}: {health.get('reason', 'a problem')}"
    if _backend is not None and _backend[0] == "none":
        return False, f"can't run here ({_backend[1]})"
    free = free_memory_mb()
    needed = ANSWER_NEEDS_MB if _backend else LOAD_NEEDS_MB
    if free is not None and free < needed:
        return False, f"not enough free memory ({free:.0f} MB free, needs {needed} MB)"
    return True, "ready" if _backend else "loading"


def status():
    """One line for the admin panel."""
    ok, why = usable()
    if ok and why == "ready":
        name = {"llama": "llama.cpp", "transformers": "PyTorch"}[_backend[0]]
        return f"✅ Ready ({name})"
    if ok:
        return "⏳ Loading in the background"
    return {"turned off": "⛔ Turned off"}.get(why, f"😴 Not in use: {why}")


def wake_up():
    """Admin: end a rest early, and try loading again if it had failed."""
    global _errors_in_row, _backend
    _errors_in_row = 0
    with _start_lock:
        if _backend is not None and _backend[0] == "none":
            _backend = None
    _update_health(off_until=0, reason=None)


def _set_busy(what):
    """Mark the AI busy (loading/answering), or not busy with what=None. If the
    site dies while busy, the next start sees the mark and rests the AI."""
    global _busy_here
    _busy_here = what is not None
    _update_health(busy_since=time.time() if what else None, busy_with=what)


def _clear_busy_on_exit():
    """A normal shutdown (redeploy, restart, Ctrl+C) is not a crash."""
    if _busy_here:
        try:
            _update_health(busy_since=None, busy_with=None)
        except Exception:
            pass


atexit.register(_clear_busy_on_exit)


# ----------------------------------------------------------------- loading --

def start(store=None):
    """Call when the app runs: keeps the health record in `store` (the
    database), notices a crash of the previous run, and starts loading the
    model in the background. Cheap to call again."""
    global _store, _crash_checked, _loader, _backend
    with _start_lock:
        if store is not None:
            _store = store
        if not _crash_checked:
            _crash_checked = True
            _notice_previous_crash()
        # Loading failed (e.g. the download broke off): try again after a while
        if (_backend is not None and _backend[0] == "none"
                and time.time() - _failed_at > RETRY_LOAD_SECONDS):
            _backend = None
        if _backend is None and (_loader is None or not _loader.is_alive()) and usable()[0]:
            _loader = threading.Thread(target=_load, name="shivai-ai-loader", daemon=True)
            _loader.start()


def _ready_engine():
    """The loaded model, waiting a little for one still loading; None if not ready."""
    if _backend is None:
        start()
        if _loader is not None:
            _loader.join(LOAD_WAIT_SECONDS)
    if _backend is None or _backend[0] == "none":
        return None
    return _backend


def _load():
    """Load the model once (the first time also downloads it)."""
    global _backend, _failed_at
    with _load_lock:
        if _backend is not None:
            return _backend
        if not usable()[0]:        # e.g. not enough memory: try again later
            return None
        _set_busy("loading")
        try:
            _backend = _open_engine()
        finally:
            _set_busy(None)
        if _backend[0] == "none":
            _failed_at = time.time()
        return _backend


def _open_engine():
    errors = []
    try:
        from huggingface_hub import hf_hub_download
        from llama_cpp import Llama

        path = hf_hub_download(GGUF_REPO, GGUF_FILE)
        threads = max(1, min(4, os.cpu_count() or 1))
        return "llama", Llama(model_path=path, n_ctx=2048, n_threads=threads, verbose=False)
    except Exception as error:  # not installed, or blocked (Windows Application Control)
        errors.append(f"llama.cpp: {type(error).__name__}")
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))
        tokenizer = AutoTokenizer.from_pretrained(REPO)
        model = AutoModelForCausalLM.from_pretrained(REPO, dtype=torch.float32, use_kernels=False)
        model.eval()
        return "transformers", (tokenizer, model)
    except Exception as error:
        errors.append(f"transformers: {type(error).__name__}")
    return "none", "; ".join(errors)


# --------------------------------------------------------------- answering --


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


STREAM_EVERY = 0.08   # seconds between updates of the text shown while writing


def answer(question, history=(), on_text=None):
    """The model's answer, or None whenever the AI can't answer safely right
    now (turned off, resting, low memory, busy, still loading, error).

    on_text(text_so_far) is called while the answer is being written, so it
    can be shown word by word."""
    global _errors_in_row
    if len(question) > MAX_QUESTION_CHARS:
        return None   # too long for the model; not an error, so the AI doesn't rest
    if not usable()[0]:
        return None
    engine = _ready_engine()
    if engine is None:
        return None
    if not _run_lock.acquire(timeout=QUEUE_SECONDS):
        return None  # someone else's answer is taking long: don't keep this user waiting
    try:
        if not usable()[0]:  # memory may have run low meanwhile
            return None
        _set_busy("answering")
        try:
            text = _generate(engine, build_messages(question, history), on_text)
        except Exception as error:
            if not _too_long(error):   # a long chat is not the model's fault
                _record_error(error)
            return None
        finally:
            _set_busy(None)
        _errors_in_row = 0
        return clean(text)
    finally:
        _run_lock.release()


def _too_long(error):
    """llama.cpp says "Requested tokens (…) exceed context window of 2048"."""
    return isinstance(error, ValueError) and "context" in str(error).lower()


class _Shower:
    """Passes the text written so far to on_text, at most every STREAM_EVERY seconds."""

    def __init__(self, on_text):
        self.on_text, self.last = on_text, 0.0

    def __call__(self, text):
        if self.on_text and text.strip() and time.monotonic() - self.last >= STREAM_EVERY:
            self.last = time.monotonic()
            self.on_text(text)


def _pieces(engine, messages, stop):
    """Yield the answer piece by piece, for at most ANSWER_SECONDS."""
    kind, model = engine
    if kind == "llama":
        for chunk in model.create_chat_completion(messages=messages, max_tokens=MAX_TOKENS,
                                                  temperature=0.3, repeat_penalty=1.1, stream=True):
            yield chunk["choices"][0].get("delta", {}).get("content") or ""
    else:
        yield from _transformers_pieces(model, messages, stop)


def _generate(engine, messages, on_text=None):
    started, parts, show = time.monotonic(), [], _Shower(on_text)
    stop = threading.Event()
    pieces = _pieces(engine, messages, stop)
    try:
        for piece in pieces:
            parts.append(piece)
            show("".join(parts))
            if time.monotonic() - started > ANSWER_SECONDS:
                break
    finally:
        stop.set()        # e.g. the visitor sent a new message meanwhile
        pieces.close()
    return "".join(parts)


def _transformers_pieces(engine, messages, stop):
    import torch
    from transformers import StoppingCriteria, StoppingCriteriaList, TextIteratorStreamer

    class StopWhenAsked(StoppingCriteria):
        def __call__(self, input_ids, scores, **kwargs):
            return stop.is_set()

    tokenizer, model = engine
    inputs = tokenizer.apply_chat_template(messages, add_generation_prompt=True,
                                           return_tensors="pt", return_dict=True)
    streamer = TextIteratorStreamer(tokenizer, skip_prompt=True, skip_special_tokens=True,
                                    timeout=ANSWER_SECONDS + 15)

    def run():
        with torch.no_grad():
            model.generate(**inputs, max_new_tokens=MAX_TOKENS, do_sample=False,
                           repetition_penalty=1.1, max_time=ANSWER_SECONDS, streamer=streamer,
                           stopping_criteria=StoppingCriteriaList([StopWhenAsked()]))

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    try:
        yield from streamer
    finally:
        stop.set()
        worker.join(ANSWER_SECONDS + 15)   # the model must be free before the next answer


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
