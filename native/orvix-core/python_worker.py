"""ORVIX Local Audio, Noise Gate, Hybrid ASR & Windows Text Insertion Worker.

Implements:
  - Strategy B microphone lifecycle (pre-initialized 16 kHz mono 30 ms stream
    with software privacy gate + explicit stop/close on disable)
  - Global Right Alt (VK_RMENU = 0xA5) press/release detection on Windows
  - Noise-gate / speech-activity check + leading/trailing silence trimming
  - Live streaming preview via Moonshine Small Streaming
  - Final-pass refinement via whisper.cpp (base.en-q5_1) for >= 2.0s utterances,
    with Moonshine direct fast-path for short commands (< 2.0s)
  - Safe Windows Unicode text insertion (SendInput KEYEVENTF_UNICODE) into the
    previously focused external application
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

REPO_ROOT = Path(__file__).resolve().parents[2]
_BENCH_DIR = Path(os.environ.get("ORVIX_BENCHMARK_DIR", str(REPO_ROOT / "tests" / "performance")))
if not _BENCH_DIR.exists():
    _BENCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_BENCH_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_asr import (  # noqa: E402
    FRAME_SAMPLES,
    MODELS_DIR as _DEFAULT_MODELS_DIR,
    SAMPLE_RATE,
    MoonshineStreamingRecognizer,
    TranscriptEvent,
)
MODELS_DIR = Path(os.environ.get("ORVIX_MODELS_DIR", str(_DEFAULT_MODELS_DIR)))
from commands import try_execute_command  # noqa: E402

VK_RMENU = 0xA5  # Windows Right Alt
SPEECH_GATE_DBFS = -42.0
WAKE_GATE_DBFS = -52.0
MIN_SPEECH_FRAMES = 3  # ~90 ms of speech above noise gate
USER_DATA_DIR = Path(os.environ.get("ORVIX_USER_DATA_DIR", str(MODELS_DIR)))
WAKE_PROFILE_PATH = USER_DATA_DIR / "adaptive_wake_profile.npz"
ADAPTIVE_PROFILE_PATH = USER_DATA_DIR / "adaptive_profile.json"
MAX_RECORD_CHUNKS = 120000  # Up to ~60 minutes of 30ms frames

# --- Win32 SendInput structs for Unicode text insertion ---
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_RETURN = 0x0D


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def _get_foreground_title() -> str:
    if sys.platform == "darwin":
        res = subprocess.run(
            ["osascript", "-e", 'tell application "System Events" to get name of first application process whose frontmost is true'],
            capture_output=True, text=True, check=False,
        )
        return res.stdout.strip()
    if os.name != "nt":
        return ""
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value.strip()


def _win32_clipboard_paste(text: str) -> bool:
    """Fast Win32 CF_UNICODETEXT paste for long text (>120 chars), avoiding SendInput 2000-char limits."""
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    VK_CONTROL = 0x11

    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    u32.GetClipboardData.restype = wintypes.HANDLE
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    prev_text: str | None = None
    if u32.OpenClipboard(0):
        try:
            h_prev = u32.GetClipboardData(CF_UNICODETEXT)
            if h_prev:
                ptr = k32.GlobalLock(h_prev)
                if ptr:
                    prev_text = ctypes.wstring_at(ptr)
                    k32.GlobalUnlock(h_prev)
            raw = text.encode("utf-16-le") + b"\x00\x00"
            h_mem = k32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
            if not h_mem:
                return False
            dst = k32.GlobalLock(h_mem)
            if not dst:
                return False
            ctypes.memmove(dst, raw, len(raw))
            k32.GlobalUnlock(h_mem)
            u32.EmptyClipboard()
            u32.SetClipboardData(CF_UNICODETEXT, h_mem)
        finally:
            u32.CloseClipboard()
    else:
        return False

    # Send Ctrl+V with hardware scan codes after brief clipboard settle
    time.sleep(0.03)
    sc_ctrl = u32.MapVirtualKeyW(VK_CONTROL, 0)
    sc_v = u32.MapVirtualKeyW(ord("V"), 0)
    downs = (INPUT * 2)(
        INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=VK_CONTROL, wScan=sc_ctrl, dwFlags=0, time=0, dwExtraInfo=0))),
        INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=ord("V"), wScan=sc_v, dwFlags=0, time=0, dwExtraInfo=0))),
    )
    ups = (INPUT * 2)(
        INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=ord("V"), wScan=sc_v, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0))),
        INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=VK_CONTROL, wScan=sc_ctrl, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0))),
    )
    u32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    u32.SendInput.restype = wintypes.UINT
    u32.SendInput(2, downs, ctypes.sizeof(INPUT))
    time.sleep(0.03)
    u32.SendInput(2, ups, ctypes.sizeof(INPUT))

    if prev_text is not None:
        time.sleep(0.12)
        if u32.OpenClipboard(0):
            try:
                raw_prev = prev_text.encode("utf-16-le") + b"\x00\x00"
                h_prev_new = k32.GlobalAlloc(GMEM_MOVEABLE, len(raw_prev))
                if h_prev_new:
                    dst = k32.GlobalLock(h_prev_new)
                    if dst:
                        ctypes.memmove(dst, raw_prev, len(raw_prev))
                        k32.GlobalUnlock(h_prev_new)
                        u32.EmptyClipboard()
                        u32.SetClipboardData(CF_UNICODETEXT, h_prev_new)
            finally:
                u32.CloseClipboard()
    return True


def _send_unicode_text(text: str) -> None:
    """Insert finalized text into the active Windows or macOS application."""
    if not text:
        return
    if sys.platform == "darwin":
        prev = subprocess.run(["pbpaste"], capture_output=True, check=False).stdout
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=False)
        subprocess.run(
            ["osascript", "-e", 'tell application "System Events" to keystroke "v" using command down'],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        time.sleep(0.15)
        subprocess.run(["pbcopy"], input=prev, check=False)
        return
    if os.name != "nt":
        return
    if len(text) > 120 and _win32_clipboard_paste(text):
        return
    user32 = ctypes.windll.user32
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    inputs: list[INPUT] = []
    for ch in text:
        if ch == "\n":
            inputs.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=VK_RETURN, wScan=0, dwFlags=0, time=0, dwExtraInfo=0))))
            inputs.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=VK_RETURN, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0))))
            continue
        if ch == "\r":
            continue
        utf16 = ch.encode("utf-16-le")
        for i in range(0, len(utf16), 2):
            code = int.from_bytes(utf16[i : i + 2], "little")
            inputs.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0))))
            inputs.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0))))

    if not inputs:
        return
    # Chunk SendInput in 400-event batches so long strings never overflow Windows input queue
    for start in range(0, len(inputs), 400):
        batch = inputs[start : start + 400]
        arr = (INPUT * len(batch))(*batch)
        user32.SendInput(len(batch), arr, ctypes.sizeof(INPUT))
        if start + 400 < len(inputs):
            time.sleep(0.01)


def _trim_leading_trailing_silence(audio: np.ndarray, thresh_db: float = SPEECH_GATE_DBFS, pad_ms: int = 300) -> tuple[np.ndarray, int]:
    """Trim leading/trailing silence (without mid-utterance splicing) and return active frame count."""
    n_frames = len(audio) // FRAME_SAMPLES
    if n_frames == 0:
        return audio, 0
    frames = audio[: n_frames * FRAME_SAMPLES].reshape(n_frames, FRAME_SAMPLES)
    fdb = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(frames**2, axis=1)), 1e-9))
    active = np.where(fdb > thresh_db)[0]
    if len(active) < MIN_SPEECH_FRAMES:
        return audio, len(active)
    pad_frames = max(1, pad_ms // 30)
    s = max(0, int(active[0]) - pad_frames)
    e = min(n_frames, int(active[-1]) + 1 + pad_frames)
    return audio[s * FRAME_SAMPLES : e * FRAME_SAMPLES], len(active)


def _clean_asr_artifacts(text: str) -> str:
    """Remove bracketed non-speech Whisper artifacts like [BLANK_AUDIO] or (music)."""
    cleaned = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", text).strip()
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_wake_embedding(audio: np.ndarray) -> np.ndarray | None:
    """Extract a normalized 16x24 log-spectrum template for personal wake-word matching."""
    n_frames = len(audio) // FRAME_SAMPLES
    if n_frames < 3:
        return None
    frames = audio[: n_frames * FRAME_SAMPLES].reshape(n_frames, FRAME_SAMPLES)
    fdb = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(frames**2, axis=1)), 1e-9))
    active = np.where(fdb > WAKE_GATE_DBFS)[0]
    if len(active) < 3:
        return None
    speech_frames = frames[active[0] : active[-1] + 1]
    window = np.hanning(FRAME_SAMPLES).astype(np.float32)
    spec = np.abs(np.fft.rfft(speech_frames * window, axis=1))[:, 1:97]
    # Group into 24 frequency bands and take log energy
    bands = np.log1p(spec.reshape(spec.shape[0], 24, 4).mean(axis=2))
    # Resample time axis to fixed 16 steps
    idx = np.linspace(0, bands.shape[0] - 1, 16)
    resampled = np.array([np.interp(idx, np.arange(bands.shape[0]), bands[:, c]) for c in range(24)]).T
    vec = resampled.flatten().astype(np.float32)
    vec -= vec.mean()
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 1e-6 else None


_emit_lock = threading.Lock()


def emit(event: dict) -> None:
    payload = json.dumps(event) + "\n"
    with _emit_lock:
        sys.stdout.write(payload)
        sys.stdout.flush()


class OrvixWorker:
    def __init__(self) -> None:
        self.state = "WakeListening"
        self.hands_free_enabled = True
        self.wake_phrase = "type"
        self.silence_endpoint_ms = 1500
        self.mic_disabled = False
        self.selected_device: int | None = None
        self.lock = threading.Lock()
        self.dictation_source = "push_to_talk"
        self.dictation_had_speech = False
        self.audio_q: queue.Queue[np.ndarray] = queue.Queue()
        self.recorded_chunks: list[np.ndarray] = []
        self.stream: sd.InputStream | None = None
        self.live_text = ""

        self.moonshine = MoonshineStreamingRecognizer(arch_name="small-streaming")
        self.wake_transcriber = None
        self.wake_templates: list[np.ndarray] = []
        self.enrolling_wake = False
        self.enroll_samples: list[np.ndarray] = []
        self.calibrating_phrase: str | None = None
        self.whisper = None
        self.dictionary: dict[str, str] = {}
        self.learned_wake_aliases: list[str] = []
        self.learned_cmd_aliases: dict[str, str] = {}
        self.word_freq: dict[str, int] = {}
        self.sessions_learned = 0
        self._load_wake_profile()
        self._load_adaptive_profile()
        threading.Thread(target=self._init_runtime, daemon=True).start()

    def _init_runtime(self) -> None:
        self._load_models()
        self._open_stream()
        self._emit_adaptive_stats()

    def _emit_adaptive_stats(self) -> None:
        emit({
            "type": "adaptive_stats",
            "wakeSamples": len(self.wake_templates),
            "vocabCount": len(self.dictionary) + len(self.word_freq),
            "sessionsLearned": self.sessions_learned,
        })

    def _load_wake_profile(self) -> None:
        builtin_profile = Path(__file__).resolve().parent / "wake_profile.npz"
        profile_path = WAKE_PROFILE_PATH if WAKE_PROFILE_PATH.exists() else builtin_profile
        if profile_path.exists():
            try:
                data = np.load(profile_path)
                self.wake_templates = [data[k] for k in data.files]
            except Exception:
                self.wake_templates = []

    def _learn_wake_sample(self, audio_seg: np.ndarray) -> None:
        emb = _extract_wake_embedding(audio_seg)
        if emb is None:
            return
        self.wake_templates.append(emb)
        if len(self.wake_templates) > 16:
            self.wake_templates = self.wake_templates[-16:]
        try:
            WAKE_PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
            np.savez(WAKE_PROFILE_PATH, *self.wake_templates)
            self._emit_adaptive_stats()
        except Exception:
            pass

    def _load_adaptive_profile(self) -> None:
        if ADAPTIVE_PROFILE_PATH.exists():
            try:
                data = json.loads(ADAPTIVE_PROFILE_PATH.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.dictionary = {
                        str(k).lower(): str(v)
                        for k, v in (data.get("dictionary") or {}).items()
                        if k and v
                    }
                    self.learned_wake_aliases = [
                        str(x).lower() for x in (data.get("learned_wake_aliases") or []) if x
                    ]
                    self.learned_cmd_aliases = {
                        str(k).lower(): str(v).lower()
                        for k, v in (data.get("learned_cmd_aliases") or {}).items()
                        if k and v
                    }
                    self.word_freq = {
                        str(k): int(v)
                        for k, v in (data.get("word_freq") or {}).items()
                    }
                    self.sessions_learned = int(data.get("sessions_learned", 0))
            except Exception:
                pass

    def _save_adaptive_profile(self) -> None:
        try:
            ADAPTIVE_PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
            top_words = dict(sorted(self.word_freq.items(), key=lambda kv: kv[1], reverse=True)[:500])
            ADAPTIVE_PROFILE_PATH.write_text(
                json.dumps({
                    "dictionary": self.dictionary,
                    "learned_wake_aliases": self.learned_wake_aliases[-24:],
                    "learned_cmd_aliases": self.learned_cmd_aliases,
                    "word_freq": top_words,
                    "sessions_learned": self.sessions_learned,
                }),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _apply_adaptive_vocab(self, text: str) -> str:
        out = text
        for spoken, replacement in self.dictionary.items():
            if spoken:
                out = re.sub(rf"\b{re.escape(spoken)}\b", replacement, out, flags=re.IGNORECASE)
        return out

    def _record_learned_session(self, text: str) -> None:
        words = re.findall(r"[A-Za-z0-9'-]{3,}", text)
        for w in words:
            self.word_freq[w] = self.word_freq.get(w, 0) + 1
        self.sessions_learned += 1
        self._save_adaptive_profile()
        self._emit_adaptive_stats()

    def _load_models(self) -> None:
        try:
            import moonshine_voice
            from moonshine_voice.transcriber import Transcriber
            from pywhispercpp.model import Model

            self.moonshine.load()
            try:
                wake_path, wake_arch = moonshine_voice.get_model_for_language(
                    "en", moonshine_voice.ModelArch.BASE
                )
            except Exception:
                wake_path, wake_arch = moonshine_voice.get_model_for_language(
                    "en", moonshine_voice.ModelArch.TINY
                )
            self.wake_transcriber = Transcriber(model_path=wake_path, model_arch=wake_arch)

            models_dir = str(MODELS_DIR / "whispercpp")
            self.whisper = Model(
                "base.en-q5_1",
                models_dir=models_dir,
                n_threads=4,
                print_realtime=False,
                print_progress=False,
            )
            emit({"type": "pong", "version": "0.1.0-hybrid-py"})
        except Exception as exc:
            emit({"type": "error", "code": "MODEL_LOAD_ERR", "message": str(exc)})

    def _open_stream(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

        if self.mic_disabled:
            return

        def cb(indata, frames, ti, status) -> None:
            if self.mic_disabled or self.state not in ("WakeListening", "Dictating"):
                return
            chunk = indata[:, 0].copy()
            self.audio_q.put(chunk)

        try:
            self.stream = sd.InputStream(
                device=self.selected_device,
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=FRAME_SAMPLES,
                callback=cb,
            )
            self.stream.start()
        except Exception as exc:
            emit({"type": "error", "code": "MIC_OPEN_ERR", "message": str(exc)})

    def _set_state(self, next_state: str, reason: str | None = None) -> None:
        self.state = next_state
        payload: dict = {"type": "state_changed", "state": next_state}
        if reason:
            payload["reason"] = reason
        emit(payload)

    def _ready_state(self) -> str:
        if self.mic_disabled:
            return "Idle"
        return "WakeListening" if self.hands_free_enabled else "Idle"

    def start_dictation(self, source: str = "push_to_talk") -> None:
        with self.lock:
            if self.mic_disabled:
                emit({"type": "error", "code": "MIC_DISABLED", "message": "Microphone is disabled by privacy control."})
                return
            if self.state in ("Dictating", "Finalizing", "Inserting"):
                return
            if self.stream is None:
                self._open_stream()
            while not self.audio_q.empty():
                self.audio_q.get_nowait()
            self.recorded_chunks.clear()
            self.live_text = ""
            self.dictation_source = source
            self.dictation_had_speech = False

            def on_ev(ev: TranscriptEvent) -> None:
                self.live_text = ev.text
                emit(
                    {
                        "type": "transcript_update",
                        "segment": {
                            "text": ev.text,
                            "isStable": ev.is_final,
                            "isFinal": False,
                            "engine": "moonshine-small",
                            "timestampMs": int(time.time() * 1000),
                        },
                    }
                )

            self.moonshine.start(on_ev)
            self._set_state("Dictating", source)

    def stop_dictation(self) -> None:
        with self.lock:
            if self.state != "Dictating":
                return
            self._set_state("Finalizing")
            while not self.audio_q.empty():
                chunk = self.audio_q.get_nowait()
                self.recorded_chunks.append(chunk)
                self.moonshine.feed_audio(chunk)
            chunks_snapshot = list(self.recorded_chunks)
            self.recorded_chunks.clear()

        try:
            moonshine_final = _clean_asr_artifacts(self.moonshine.finish())
            final_text = ""
            used_engine = "moonshine-small"

            if chunks_snapshot:
                full_audio = np.concatenate(chunks_snapshot)
                trimmed_audio, active_frames = _trim_leading_trailing_silence(full_audio)
                if active_frames < MIN_SPEECH_FRAMES:
                    return

                final_text = moonshine_final
                dur_s = len(trimmed_audio) / SAMPLE_RATE
                # Run whisper.cpp refinement only on short/medium clips (<=25s) so 2-5 min recordings finish in <3s
                if self.whisper is not None and 2.0 <= dur_s <= 25.0:
                    try:
                        segs = self.whisper.transcribe(trimmed_audio)
                        w_text = _clean_asr_artifacts(" ".join(s.text.strip() for s in segs))
                        if w_text:
                            final_text = w_text
                            used_engine = "whisper.cpp-base.en-q5_1"
                    except Exception as exc:
                        emit({"type": "error", "code": "WHISPER_ERR", "message": str(exc)})
                elif not final_text and self.whisper is not None and dur_s > 25.0:
                    try:
                        segs = self.whisper.transcribe(trimmed_audio)
                        w_text = _clean_asr_artifacts(" ".join(s.text.strip() for s in segs))
                        if w_text:
                            final_text = w_text
                            used_engine = "whisper.cpp-base.en-q5_1"
                    except Exception as exc:
                        emit({"type": "error", "code": "WHISPER_ERR", "message": str(exc)})

            if final_text:
                # Handle trailing editing/submit phrases spoken at the end of a dictation
                trailing_enter = False
                m_tail_del = re.match(r"^(.*?)[,\s]+delete the last word[.!?]*$", final_text, re.IGNORECASE)
                if m_tail_del:
                    words = m_tail_del.group(1).strip().split()
                    final_text = " ".join(words[:-1]) if words else ""
                m_tail_clear = re.match(r"^(.*?)[,\s]+(start over|delete the whole line)[.!?]*$", final_text, re.IGNORECASE)
                if m_tail_clear:
                    final_text = ""
                m_tail_send = re.match(r"^(.*?)[,\s]+(send it|press enter|enter|submit)[.!?]*$", final_text, re.IGNORECASE)
                if m_tail_send and m_tail_send.group(1).strip():
                    final_text = m_tail_send.group(1).strip()
                    trailing_enter = True

                if not final_text:
                    return

                if self.dictation_source == "wake_word":
                    final_text = re.sub(
                        rf"^\s*{re.escape(self.wake_phrase)}[\s,.:;-]*",
                        "",
                        final_text,
                        count=1,
                        flags=re.IGNORECASE,
                    ).strip()
                    if not final_text:
                        return
                    cmd_action = None
                else:
                    cmd_action = try_execute_command(final_text)
                if not cmd_action:
                    final_text = self._apply_adaptive_vocab(final_text)
                    self._record_learned_session(final_text)
                emit(
                    {
                        "type": "transcript_update",
                        "segment": {
                            "text": f"[CMD] {final_text}" if cmd_action else final_text,
                            "isStable": True,
                            "isFinal": True,
                            "engine": used_engine,
                            "timestampMs": int(time.time() * 1000),
                        },
                    }
                )
                if cmd_action == "app:exit_orvix":
                    self.shutdown_and_exit()
                    return
                if cmd_action:
                    emit({"type": "text_inserted", "text": final_text, "targetApp": cmd_action})
                else:
                    target_title = _get_foreground_title()
                    is_self_window = target_title.lower() in ("orvix", "electron")
                    if not is_self_window:
                        self._set_state("Inserting")
                        _send_unicode_text(final_text)
                        if trailing_enter:
                            try_execute_command("enter")
                        emit({"type": "text_inserted", "text": final_text, "targetApp": target_title or "active"})
        except Exception as exc:
            emit({"type": "error", "code": "STOP_DICTATION_ERR", "message": str(exc)})
        finally:
            self._set_state(self._ready_state())

    def shutdown_and_exit(self) -> None:
        emit({"type": "exit_app", "reason": "voice_command"})
        with self.lock:
            if self.stream is not None:
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception:
                    pass
                self.stream = None
        try:
            self.moonshine.close()
        except Exception:
            pass
        os._exit(0)

    def cancel_session(self) -> None:
        with self.lock:
            if self.state == "Dictating":
                try:
                    self.moonshine.finish()
                except Exception:
                    pass
            self.recorded_chunks.clear()
            self._set_state(self._ready_state(), "cancelled")

    def set_mic_disabled(self, disabled: bool) -> None:
        with self.lock:
            self.mic_disabled = disabled
            if disabled and self.stream is not None:
                self.stream.stop()
                self.stream.close()
                self.stream = None
            elif not disabled:
                self._open_stream()
            self._set_state(self._ready_state(), "mic_disabled" if disabled else "mic_enabled")

    def list_audio_devices(self) -> None:
        default_in = sd.default.device[0]
        devices = []
        for idx, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                devices.append(
                    {
                        "id": str(idx),
                        "name": d["name"],
                        "isDefault": idx == default_in,
                        "sampleRateHz": int(d["default_samplerate"]),
                    }
                )
        emit({"type": "audio_devices", "devices": devices})

    def start_wake_enrollment(self) -> None:
        with self.lock:
            self.enrolling_wake = True
            self.enroll_samples.clear()
            self._set_state("WakeListening", "enroll_started")

    def start_phrase_calibration(self, phrase: str) -> None:
        clean = phrase.strip().lower()
        if not clean:
            return
        with self.lock:
            self.calibrating_phrase = clean
            self._set_state("WakeListening", "calibration_started")

    def _match_wake_template(self, audio_seg: np.ndarray) -> float:
        if not self.wake_templates:
            return 0.0
        emb = _extract_wake_embedding(audio_seg)
        if emb is None:
            return 0.0
        return max(float(np.dot(emb, tmpl)) for tmpl in self.wake_templates)

    def feed_loop(self) -> None:
        last_level_ts = 0.0
        wake_pre_roll: list[np.ndarray] = []
        wake_chunks: list[np.ndarray] = []
        wake_active_frames = 0
        wake_silence_frames = 0
        dictation_silence_frames = 0

        while True:
            try:
                chunk = self.audio_q.get(timeout=0.05)
            except queue.Empty:
                continue

            try:
                rms = float(np.sqrt(np.mean(chunk**2)))
                db = 20.0 * np.log10(max(rms, 1e-9))
                is_speech = db > SPEECH_GATE_DBFS
                is_wake_speech = db > WAKE_GATE_DBFS

                if self.state == "WakeListening":
                    if is_wake_speech:
                        if wake_active_frames == 0 and wake_pre_roll:
                            wake_chunks.extend(wake_pre_roll)
                            wake_pre_roll.clear()
                        wake_chunks.append(chunk)
                        wake_active_frames += 1
                        wake_silence_frames = 0
                    elif wake_active_frames > 0:
                        wake_chunks.append(chunk)
                        wake_silence_frames += 1
                    else:
                        wake_pre_roll.append(chunk)
                        if len(wake_pre_roll) > 5:
                            wake_pre_roll.pop(0)

                    # Trigger lightweight wake check after short pause (240ms) or 1.5s max buffer
                    if wake_active_frames >= 3 and (wake_silence_frames >= 8 or len(wake_chunks) >= 50):
                        audio_seg = np.concatenate(wake_chunks)
                        wake_chunks.clear()
                        wake_active_frames = 0
                        wake_silence_frames = 0

                        if self.enrolling_wake:
                            emb = _extract_wake_embedding(audio_seg)
                            if emb is not None:
                                self.enroll_samples.append(emb)
                                emit({"type": "wake_enrolled", "sampleCount": len(self.enroll_samples)})
                                if len(self.enroll_samples) >= 3:
                                    WAKE_PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
                                    np.savez(WAKE_PROFILE_PATH, *self.enroll_samples)
                                    self.wake_templates = list(self.enroll_samples)
                                    self.enrolling_wake = False
                            continue

                        sim = self._match_wake_template(audio_seg)
                        heard = ""
                        if self.wake_transcriber is not None:
                            try:
                                seg_for_asr = audio_seg
                                if len(seg_for_asr) < int(0.7 * SAMPLE_RATE):
                                    seg_for_asr = np.concatenate([seg_for_asr, np.zeros(int(0.25 * SAMPLE_RATE), dtype=np.float32)])
                                tr = self.wake_transcriber.transcribe_without_streaming(
                                    seg_for_asr.tolist(), SAMPLE_RATE
                                )
                                heard = " ".join(ln.text for ln in tr.lines).strip().lower()
                            except Exception:
                                pass

                        if self.calibrating_phrase:
                            target = self.calibrating_phrase
                            self.calibrating_phrase = None
                            heard_norm = re.sub(r"[.!?,;:]+$", "", heard).strip()
                            if target == self.wake_phrase:
                                self._learn_wake_sample(audio_seg)
                                if heard_norm and heard_norm != target and heard_norm not in self.learned_wake_aliases:
                                    self.learned_wake_aliases.append(heard_norm)
                            elif heard_norm and heard_norm != target:
                                self.learned_cmd_aliases[heard_norm] = target
                            self._save_adaptive_profile()
                            self._emit_adaptive_stats()
                            emit({"type": "calibration_result", "phrase": target, "heard": heard_norm, "ok": True})
                            continue

                        emit({"type": "wake_debug", "heard": heard, "similarity": round(sim, 3)})
                        heard_norm = re.sub(r"[.!?,;:]+$", "", heard).strip()
                        wake_cmd_aliases = {"pace": "paste", "taste": "paste", "based": "paste", "passed": "paste"}
                        wake_match = re.search(rf"\b{re.escape(self.wake_phrase)}\b", heard) if heard else None
                        if not wake_match and self.wake_phrase == "type" and heard and len(heard.split()) <= 2:
                            wake_match = re.search(r"\b(typed|types|tight)\b", heard)
                        if not wake_match and heard_norm and heard_norm in self.learned_wake_aliases:
                            wake_match = re.search(rf"\b{re.escape(heard_norm)}\b", heard)
                        if wake_match:
                            # Day-by-day speaker adaptation: learn how THIS user pronounces the wake word
                            self._learn_wake_sample(audio_seg)
                            after_wake = re.sub(
                                rf"^.*?\b{re.escape(wake_match.group(0))}\b[\s,.:;-]*",
                                "",
                                heard,
                                count=1,
                            ).strip()
                            self.start_dictation(source="wake_word")
                            if after_wake:
                                with self.lock:
                                    self.recorded_chunks.append(audio_seg)
                                self.moonshine.feed_audio(audio_seg)
                                self.dictation_had_speech = True
                            dictation_silence_frames = 0
                        else:
                            mapped_cmd = self.learned_cmd_aliases.get(
                                heard_norm, wake_cmd_aliases.get(heard_norm, heard)
                            )
                            cmd_action = try_execute_command(mapped_cmd) if mapped_cmd else None
                            if cmd_action == "app:exit_orvix":
                                self.shutdown_and_exit()
                                return
                            if cmd_action:
                                emit({"type": "text_inserted", "text": heard, "targetApp": cmd_action})
                            elif sim >= 0.72:
                                self.start_dictation(source="wake_word")
                                dictation_silence_frames = 0
                    elif wake_silence_frames >= 10:
                        wake_chunks.clear()
                        wake_active_frames = 0
                        wake_silence_frames = 0
                    continue

                if self.state == "Dictating":
                    with self.lock:
                        if len(self.recorded_chunks) < MAX_RECORD_CHUNKS:
                            self.recorded_chunks.append(chunk)
                    if is_speech:
                        self.moonshine.feed_audio(chunk)
                        self.dictation_had_speech = True
                        dictation_silence_frames = 0
                    else:
                        self.moonshine.feed_audio(np.zeros_like(chunk))
                        if self.dictation_had_speech:
                            dictation_silence_frames += 1

                    now = time.perf_counter()
                    if now - last_level_ts >= 0.045:
                        emit({"type": "audio_level", "rms": round(rms, 4)})
                        last_level_ts = now

                    if (
                        self.dictation_source == "wake_word"
                        and self.dictation_had_speech
                        and dictation_silence_frames * 30 >= self.silence_endpoint_ms
                    ):
                        dictation_silence_frames = 0
                        threading.Thread(target=self.stop_dictation, daemon=True).start()
            except Exception as exc:
                emit({"type": "error", "code": "FEED_ERR", "message": str(exc)})

    def hotkey_loop(self) -> None:
        """Global Right Alt (VK_RMENU) push-to-talk & double-tap Esc cancel monitor on Windows."""
        user32 = ctypes.windll.user32
        VK_ESCAPE = 0x1B
        was_down = False
        esc_was_down = False
        last_esc_ts = 0.0
        while True:
            try:
                is_down = bool(user32.GetAsyncKeyState(VK_RMENU) & 0x8000)
                if is_down and not was_down:
                    self.start_dictation()
                elif not is_down and was_down:
                    self.stop_dictation()
                was_down = is_down

                esc_down = bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
                if esc_down and not esc_was_down:
                    now = time.perf_counter()
                    if now - last_esc_ts <= 0.45 and self.state == "Dictating":
                        self.cancel_session()
                        last_esc_ts = 0.0
                    else:
                        last_esc_ts = now
                esc_was_down = esc_down
            except Exception as exc:
                emit({"type": "error", "code": "HOTKEY_ERR", "message": str(exc)})
                time.sleep(0.5)
            time.sleep(0.02)

    def hotkey_loop_mac(self) -> None:
        """Global Right Option (0x3D) push-to-talk & double-tap Esc (0x35) cancel monitor on macOS."""
        try:
            cg = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            cg.CGEventSourceKeyState.argtypes = [ctypes.c_uint32, ctypes.c_uint16]
            cg.CGEventSourceKeyState.restype = ctypes.c_bool
        except Exception as exc:
            emit({"type": "error", "code": "MAC_HOTKEY_INIT_ERR", "message": str(exc)})
            return
        was_down = False
        esc_was_down = False
        last_esc_ts = 0.0
        while True:
            try:
                is_down = bool(cg.CGEventSourceKeyState(0, 0x3D))
                if is_down and not was_down:
                    self.start_dictation()
                elif not is_down and was_down:
                    self.stop_dictation()
                was_down = is_down

                esc_down = bool(cg.CGEventSourceKeyState(0, 0x35))
                if esc_down and not esc_was_down:
                    now = time.perf_counter()
                    if now - last_esc_ts <= 0.45 and self.state == "Dictating":
                        self.cancel_session()
                        last_esc_ts = 0.0
                    else:
                        last_esc_ts = now
                esc_was_down = esc_down
            except Exception as exc:
                emit({"type": "error", "code": "MAC_HOTKEY_ERR", "message": str(exc)})
                time.sleep(0.5)
            time.sleep(0.02)


def main() -> None:
    worker = OrvixWorker()
    threading.Thread(target=worker.feed_loop, daemon=True).start()
    if os.name == "nt":
        threading.Thread(target=worker.hotkey_loop, daemon=True).start()
    elif sys.platform == "darwin":
        threading.Thread(target=worker.hotkey_loop_mac, daemon=True).start()

    emit({"type": "state_changed", "state": worker.state, "reason": "worker_ready"})

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except json.JSONDecodeError as exc:
            emit({"type": "error", "code": "IPC_PARSE_ERR", "message": str(exc)})
            continue
        if not isinstance(cmd, dict):
            emit({"type": "error", "code": "IPC_PARSE_ERR", "message": "Command must be a JSON object"})
            continue

        ctype = cmd.get("type")
        if ctype == "ping":
            emit({"type": "pong", "version": "0.1.0-hybrid-py"})
        elif ctype == "get_status":
            emit({"type": "state_changed", "state": worker.state})
        elif ctype == "set_mic_disabled":
            worker.set_mic_disabled(bool(cmd.get("disabled", False)))
        elif ctype == "start_push_to_talk":
            worker.start_dictation()
        elif ctype == "stop_push_to_talk":
            worker.stop_dictation()
        elif ctype == "cancel_session":
            worker.cancel_session()
        elif ctype == "list_audio_devices":
            worker.list_audio_devices()
        elif ctype == "enroll_wake_word":
            worker.start_wake_enrollment()
        elif ctype == "calibrate_phrase":
            phrase = cmd.get("phrase")
            if isinstance(phrase, str) and phrase.strip():
                worker.start_phrase_calibration(phrase)
        elif ctype == "sync_dictionary":
            raw_entries = cmd.get("entries")
            if isinstance(raw_entries, list):
                worker.dictionary = {
                    str(e.get("spoken", "")).strip().lower(): str(e.get("replacement", "")).strip()
                    for e in raw_entries
                    if isinstance(e, dict) and e.get("spoken") and e.get("replacement")
                }
                worker._save_adaptive_profile()
                worker._emit_adaptive_stats()
        elif ctype == "strip_pill_caption" and os.name == "nt":
            try:
                hwnd = int(cmd.get("hwnd", "0"))
                if hwnd:
                    u32 = ctypes.windll.user32
                    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
                    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
                    pid = wintypes.DWORD(0)
                    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    expected_pid = int(os.environ.get("ORVIX_MAIN_PID", "0") or "0")
                    if expected_pid and pid.value != expected_pid:
                        continue
                    u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
                    u32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
                    u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
                    u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
                    u32.SetWindowPos.argtypes = [
                        wintypes.HWND, wintypes.HWND,
                        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                        ctypes.c_uint,
                    ]
                    u32.SetWindowPos.restype = wintypes.BOOL

                    style = u32.GetWindowLongPtrW(hwnd, -16)  # GWL_STYLE
                    new_style = (style & ~0x00CF0000) | 0x80000000  # ~WS_OVERLAPPEDWINDOW | WS_POPUP
                    u32.SetWindowLongPtrW(hwnd, -16, new_style)
                    u32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020)
            except Exception:
                pass
        elif ctype == "update_settings":
            s = cmd.get("settings")
            if not isinstance(s, dict):
                s = {}
            if "wakePhrase" in s and isinstance(s["wakePhrase"], str) and s["wakePhrase"].strip():
                worker.wake_phrase = s["wakePhrase"].strip().lower()
            if "silenceEndpointMs" in s and isinstance(s["silenceEndpointMs"], (int, float)):
                worker.silence_endpoint_ms = max(500, min(4000, int(s["silenceEndpointMs"])))
            if "activationMode" in s:
                worker.hands_free_enabled = s["activationMode"] in ("hands_free", "both")
                worker._set_state(worker._ready_state(), "activation_mode_updated")
            if "selectedMicId" in s and s["selectedMicId"] is not None:
                try:
                    worker.selected_device = int(s["selectedMicId"])
                    worker._open_stream()
                except ValueError:
                    pass

    with worker.lock:
        if worker.stream is not None:
            try:
                worker.stream.stop()
                worker.stream.close()
            except Exception:
                pass
            worker.stream = None
    try:
        worker.moonshine.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()
