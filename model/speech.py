"""Offline speech-to-text with Vosk (no API key, nothing sent to a server).

The small English model (~40 MB download, ~70 MB unpacked) is fetched
automatically the first time someone uses voice input, and kept in models/.
"""

import io
import json
import threading
import urllib.request
import wave
import zipfile
from functools import lru_cache
from pathlib import Path

MODEL_NAME = "vosk-model-small-en-us-0.15"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
MODELS_DIR = Path("models")
MODEL_DIR = MODELS_DIR / MODEL_NAME

_download_lock = threading.Lock()


class SpeechError(Exception):
    """Voice input is unavailable (e.g. the model couldn't be downloaded)."""


def ensure_model():
    """Download and unpack the speech model if it isn't there yet."""
    if (MODEL_DIR / "am" / "final.mdl").exists():
        return MODEL_DIR

    with _download_lock:
        if (MODEL_DIR / "am" / "final.mdl").exists():
            return MODEL_DIR
        try:
            with urllib.request.urlopen(MODEL_URL, timeout=120) as response:
                data = response.read()
            MODELS_DIR.mkdir(exist_ok=True)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                archive.extractall(MODELS_DIR)
        except Exception as error:
            raise SpeechError(f"Couldn't download the speech model: {error}") from error

    return MODEL_DIR


@lru_cache(maxsize=1)
def _model():
    try:
        import vosk
    except ImportError as error:
        raise SpeechError("Voice input needs the 'vosk' package.") from error

    vosk.SetLogLevel(-1)
    return vosk.Model(str(ensure_model()))


def _to_mono_16bit(wav):
    """Return (pcm_bytes, sample_rate) as 16-bit mono, whatever the recording format."""
    import numpy as np

    channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
    raw = wav.readframes(wav.getnframes())

    if channels == 1 and width == 2:
        return raw, rate

    dtype = {1: np.uint8, 2: np.int16, 4: np.int32}.get(width)
    if dtype is None:
        raise SpeechError(f"Unsupported audio sample width: {width * 8}-bit")

    samples = np.frombuffer(raw, dtype=dtype).astype(np.float32)
    if width == 1:
        samples = (samples - 128) * 256
    elif width == 4:
        samples = samples / 65536
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)

    return np.clip(samples, -32768, 32767).astype(np.int16).tobytes(), rate


def transcribe(audio_bytes):
    """Turn a WAV recording into text. Returns "" if no speech was recognised."""
    import vosk

    try:
        wav = wave.open(io.BytesIO(audio_bytes), "rb")
    except (wave.Error, EOFError) as error:
        raise SpeechError("The recording isn't a WAV file I can read.") from error

    with wav:
        pcm, rate = _to_mono_16bit(wav)

    recognizer = vosk.KaldiRecognizer(_model(), rate)
    chunk = rate  # half a second of 16-bit audio
    for start in range(0, len(pcm), chunk):
        recognizer.AcceptWaveform(pcm[start:start + chunk])

    text = json.loads(recognizer.FinalResult()).get("text", "").strip()
    return text[:1].upper() + text[1:] if text else ""


if __name__ == "__main__":
    import sys

    for path in sys.argv[1:]:
        print(f"{path}: {transcribe(Path(path).read_bytes())!r}")
