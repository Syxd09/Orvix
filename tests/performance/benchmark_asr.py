"""ORVIX Phase 0 / 0.2 — Local Streaming ASR Benchmark Harness.

Benchmarks Moonshine Voice and sherpa-onnx on CPU using continuous 16 kHz mono
PCM frames (30 ms default) to measure:
  - Model load time
  - Microphone capture start latency & first audio frame delivery (--mode mic)
  - First partial transcript latency
  - Time between partial updates (min / mean / p95 / max)
  - Stable text latency (when words stop changing relative to final transcript)
  - Finalization latency after stopping
  - Process CPU % (raw multi-core & normalized by logical processors) + System CPU %
  - Peak and average RSS RAM (MB)
  - Reference transcript quality diff (WER, missing/incorrect/extra words, churn)

Modes:
  --mode synthetic   Feeds a 16 kHz test signal (pipeline/CPU smoke test)
  --mode wav         Replays a 16 kHz mono WAV file in real-time frames
  --mode mic         Captures live microphone audio with interim/final display
"""

from __future__ import annotations

import abc
import argparse
import dataclasses
import difflib
import os
import queue
import re
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import wave
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import psutil

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_MS / 1000)
LOGICAL_CORES = os.cpu_count() or 1

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "models"

SHERPA_DEFAULT_MODEL_NAME = "sherpa-onnx-streaming-zipformer-en-20M-2023-02-17"
SHERPA_DEFAULT_URL = (
    f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{SHERPA_DEFAULT_MODEL_NAME}.tar.bz2"
)


@dataclasses.dataclass
class TranscriptEvent:
    """Represents an interim or finalized transcript update."""

    text: str
    is_final: bool
    timestamp_s: float


@dataclasses.dataclass
class QualityReport:
    """Word-level comparison between hypothesis and reference transcripts."""

    reference: str
    hypothesis: str
    wer_pct: float
    missing_words: list[str]
    incorrect_pairs: list[tuple[str, str]]
    extra_words: list[str]
    punctuation_diffs: int
    interim_word_revisions: int


@dataclasses.dataclass
class BenchmarkMetrics:
    """Aggregated Phase 0.2 latency, CPU/RAM, and quality metrics."""

    engine: str
    model_load_s: float
    audio_duration_s: float
    mic_open_ms: Optional[float]
    mic_start_ms: Optional[float]
    first_frame_ms: Optional[float]
    first_speech_ms: Optional[float]
    first_partial_ms: Optional[float]
    first_partial_from_speech_ms: Optional[float]
    partial_interval_min_ms: Optional[float]
    partial_interval_mean_ms: Optional[float]
    partial_interval_p95_ms: Optional[float]
    partial_interval_max_ms: Optional[float]
    stable_text_ms: Optional[float]
    finalization_ms: Optional[float]
    partial_updates: int
    interim_word_revisions: int
    rtf: float
    cpu_raw_pct: float
    cpu_norm_pct: float
    system_cpu_pct: float
    avg_rss_mb: float
    peak_rss_mb: float
    transcript: str
    quality: Optional[QualityReport] = None


class StreamingRecognizer(abc.ABC):
    """Interchangeable streaming speech recognition interface (ORVIX Spec §9)."""

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Human-readable engine + model identifier."""

    @abc.abstractmethod
    def load(self) -> None:
        """Load model weights into memory (CPU)."""

    @abc.abstractmethod
    def start(self, on_event: Callable[[TranscriptEvent], None]) -> None:
        """Start a streaming recognition session."""

    @abc.abstractmethod
    def feed_audio(self, samples: np.ndarray) -> None:
        """Feed a chunk of float32 mono 16 kHz PCM samples in [-1.0, 1.0]."""

    @abc.abstractmethod
    def finish(self) -> str:
        """Signal end of speech, flush remaining audio, and return final text."""

    @abc.abstractmethod
    def close(self) -> None:
        """Release underlying native resources."""


class MoonshineStreamingRecognizer(StreamingRecognizer):
    """Streaming recognizer backed by Moonshine Voice."""

    def __init__(self, arch_name: str = "tiny-streaming", update_interval: float = 0.25):
        self._arch_name = arch_name
        self._update_interval = update_interval
        self._transcriber = None
        self._listener = None
        self._completed_lines: list[str] = []
        self._active_line: str = ""
        self._lock = threading.Lock()
        self._on_event: Optional[Callable[[TranscriptEvent], None]] = None

    @property
    def name(self) -> str:
        return f"moonshine-voice ({self._arch_name})"

    def load(self) -> None:
        import moonshine_voice
        from moonshine_voice.transcriber import Transcriber, TranscriptEventListener

        arch_map = {
            "tiny-streaming": moonshine_voice.ModelArch.TINY_STREAMING,
            "small-streaming": moonshine_voice.ModelArch.SMALL_STREAMING,
            "medium-streaming": moonshine_voice.ModelArch.MEDIUM_STREAMING,
            "base-streaming": moonshine_voice.ModelArch.BASE_STREAMING,
        }
        wanted_arch = arch_map.get(self._arch_name)
        if wanted_arch is None:
            raise ValueError(f"Unsupported Moonshine arch: {self._arch_name}")

        model_path, model_arch = moonshine_voice.get_model_for_language(
            "en", wanted_arch
        )
        self._transcriber = Transcriber(
            model_path=model_path,
            model_arch=model_arch,
            update_interval=self._update_interval,
        )

        outer = self

        class _Listener(TranscriptEventListener):
            def on_line_text_changed(self, event) -> None:
                text = (event.line.text or "").strip()
                with outer._lock:
                    outer._active_line = text
                    full_preview = " ".join(
                        [x for x in [*outer._completed_lines, text] if x]
                    )
                if outer._on_event and full_preview:
                    outer._on_event(
                        TranscriptEvent(
                            text=full_preview,
                            is_final=False,
                            timestamp_s=time.perf_counter(),
                        )
                    )

            def on_line_completed(self, event) -> None:
                text = (event.line.text or "").strip()
                with outer._lock:
                    if text:
                        outer._completed_lines.append(text)
                    outer._active_line = ""
                    full_text = " ".join(outer._completed_lines)
                if outer._on_event and full_text:
                    outer._on_event(
                        TranscriptEvent(
                            text=full_text,
                            is_final=True,
                            timestamp_s=time.perf_counter(),
                        )
                    )

            def on_error(self, event) -> None:
                print(f"[moonshine error] {event}", file=sys.stderr)

        self._listener = _Listener()
        self._transcriber.add_listener(self._listener)

    def start(self, on_event: Callable[[TranscriptEvent], None]) -> None:
        if self._transcriber is None:
            raise RuntimeError("Call load() before start().")
        with self._lock:
            self._completed_lines.clear()
            self._active_line = ""
            self._on_event = on_event
        self._transcriber.start()

    def feed_audio(self, samples: np.ndarray) -> None:
        if self._transcriber is None:
            return
        self._transcriber.add_audio(samples.tolist(), SAMPLE_RATE)

    def finish(self) -> str:
        if self._transcriber is None:
            return ""
        self._transcriber.stop()
        with self._lock:
            parts = list(self._completed_lines)
            if self._active_line:
                parts.append(self._active_line)
            return " ".join(parts).strip()

    def close(self) -> None:
        if self._transcriber is not None:
            self._transcriber.close()
            self._transcriber = None


def _ensure_sherpa_model(model_dir: Optional[Path]) -> Path:
    """Download the default streaming English Zipformer model if not present."""
    if model_dir is not None:
        if not model_dir.exists():
            raise FileNotFoundError(f"sherpa model dir not found: {model_dir}")
        return model_dir

    target_dir = MODELS_DIR / "sherpa" / SHERPA_DEFAULT_MODEL_NAME
    if target_dir.exists() and any(target_dir.glob("*.onnx")):
        return target_dir

    (MODELS_DIR / "sherpa").mkdir(parents=True, exist_ok=True)
    archive_path = MODELS_DIR / "sherpa" / f"{SHERPA_DEFAULT_MODEL_NAME}.tar.bz2"
    print(f"Downloading {SHERPA_DEFAULT_MODEL_NAME} to {target_dir} ...")
    urllib.request.urlretrieve(SHERPA_DEFAULT_URL, archive_path)
    with tarfile.open(archive_path, "r:bz2") as tar:
        tar.extractall(MODELS_DIR / "sherpa", filter="data")
    archive_path.unlink(missing_ok=True)
    return target_dir


def _pick_onnx(model_dir: Path, prefix: str) -> str:
    """Prefer int8 quantized ONNX if available, otherwise standard ONNX."""
    int8_matches = sorted(model_dir.glob(f"{prefix}*int8*.onnx"))
    if int8_matches:
        return str(int8_matches[0])
    matches = sorted(model_dir.glob(f"{prefix}*.onnx"))
    if not matches:
        raise FileNotFoundError(f"Missing {prefix}*.onnx in {model_dir}")
    return str(matches[0])


class SherpaStreamingRecognizer(StreamingRecognizer):
    """Streaming recognizer backed by sherpa-onnx OnlineRecognizer."""

    def __init__(self, model_dir: Optional[Path] = None, num_threads: int = 1):
        self._model_dir_arg = model_dir
        self._num_threads = num_threads
        self._recognizer = None
        self._stream = None
        self._on_event: Optional[Callable[[TranscriptEvent], None]] = None
        self._last_text = ""

    @property
    def name(self) -> str:
        return f"sherpa-onnx ({SHERPA_DEFAULT_MODEL_NAME}, threads={self._num_threads})"

    def load(self) -> None:
        import sherpa_onnx

        model_dir = _ensure_sherpa_model(self._model_dir_arg)
        tokens = str(model_dir / "tokens.txt")
        encoder = _pick_onnx(model_dir, "encoder")
        decoder = _pick_onnx(model_dir, "decoder")
        joiner = _pick_onnx(model_dir, "joiner")

        self._recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=tokens,
            encoder=encoder,
            decoder=decoder,
            joiner=joiner,
            num_threads=self._num_threads,
            sample_rate=SAMPLE_RATE,
            feature_dim=80,
            enable_endpoint_detection=True,
            rule1_min_trailing_silence=2.4,
            rule2_min_trailing_silence=1.2,
            rule3_min_utterance_length=20.0,
            provider="cpu",
        )

    def start(self, on_event: Callable[[TranscriptEvent], None]) -> None:
        if self._recognizer is None:
            raise RuntimeError("Call load() before start().")
        self._stream = self._recognizer.create_stream()
        self._on_event = on_event
        self._last_text = ""

    def feed_audio(self, samples: np.ndarray) -> None:
        if self._recognizer is None or self._stream is None:
            return
        self._stream.accept_waveform(SAMPLE_RATE, samples)
        while self._recognizer.is_ready(self._stream):
            self._recognizer.decode_stream(self._stream)
        text = self._recognizer.get_result(self._stream).strip()
        if text and text != self._last_text:
            self._last_text = text
            if self._on_event:
                self._on_event(
                    TranscriptEvent(
                        text=text,
                        is_final=False,
                        timestamp_s=time.perf_counter(),
                    )
                )

    def finish(self) -> str:
        if self._recognizer is None or self._stream is None:
            return ""
        tail = np.zeros(int(SAMPLE_RATE * 0.3), dtype=np.float32)
        self._stream.accept_waveform(SAMPLE_RATE, tail)
        self._stream.input_finished()
        while self._recognizer.is_ready(self._stream):
            self._recognizer.decode_stream(self._stream)
        final_text = self._recognizer.get_result(self._stream).strip()
        if self._on_event and final_text:
            self._on_event(
                TranscriptEvent(
                    text=final_text,
                    is_final=True,
                    timestamp_s=time.perf_counter(),
                )
            )
        return final_text

    def close(self) -> None:
        self._stream = None
        self._recognizer = None


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _count_interim_revisions(events: list[TranscriptEvent]) -> int:
    """Count how many times an interim update changed previously emitted words."""
    revisions = 0
    prev_words: list[str] = []
    for ev in events:
        if ev.is_final:
            continue
        cur_words = _normalize_words(ev.text)
        prefix_len = 0
        for a, b in zip(prev_words, cur_words):
            if a == b:
                prefix_len += 1
            else:
                break
        # Ignore the trailing in-progress word if only that changed; count earlier word edits.
        if len(prev_words) > 1 and prefix_len < len(prev_words) - 1:
            revisions += 1
        prev_words = cur_words
    return revisions


def _compute_stable_text_ms(
    events: list[TranscriptEvent], final_text: str, t_start: float
) -> Optional[float]:
    """Time from stream start until the full final word sequence first stabilized."""
    final_words = _normalize_words(final_text)
    if not final_words or not events:
        return None
    for ev in events:
        if _normalize_words(ev.text) == final_words:
            return (ev.timestamp_s - t_start) * 1000.0
    return (events[-1].timestamp_s - t_start) * 1000.0


def evaluate_transcript_quality(
    reference: str, hypothesis: str, interim_revisions: int
) -> QualityReport:
    """Compute word-level alignment (missing, incorrect, extra) and punctuation diffs."""
    ref_words = _normalize_words(reference)
    hyp_words = _normalize_words(hypothesis)

    sm = difflib.SequenceMatcher(a=ref_words, b=hyp_words)
    missing: list[str] = []
    incorrect: list[tuple[str, str]] = []
    extra: list[str] = []
    edits = 0

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "delete":
            missing.extend(ref_words[i1:i2])
            edits += i2 - i1
        elif tag == "insert":
            extra.extend(hyp_words[j1:j2])
            edits += j2 - j1
        elif tag == "replace":
            r_slice = ref_words[i1:i2]
            h_slice = hyp_words[j1:j2]
            paired = min(len(r_slice), len(h_slice))
            for k in range(paired):
                incorrect.append((r_slice[k], h_slice[k]))
            if len(r_slice) > paired:
                missing.extend(r_slice[paired:])
            if len(h_slice) > paired:
                extra.extend(h_slice[paired:])
            edits += max(len(r_slice), len(h_slice))

    wer_pct = (edits / max(len(ref_words), 1)) * 100.0
    ref_punct = re.findall(r"[.,!?;:]", reference)
    hyp_punct = re.findall(r"[.,!?;:]", hypothesis)
    punct_diffs = abs(len(ref_punct) - len(hyp_punct))

    return QualityReport(
        reference=reference,
        hypothesis=hypothesis,
        wer_pct=wer_pct,
        missing_words=missing,
        incorrect_pairs=incorrect,
        extra_words=extra,
        punctuation_diffs=punct_diffs,
        interim_word_revisions=interim_revisions,
    )


def _load_wav_16k_mono(wav_path: Path) -> np.ndarray:
    """Load a PCM16 WAV file and convert to float32 mono 16 kHz."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    if sampwidth != 2:
        raise ValueError(f"Expected 16-bit PCM WAV, got sample width {sampwidth} bytes")
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if sr != SAMPLE_RATE:
        new_len = int(len(audio) * SAMPLE_RATE / sr)
        audio = np.interp(
            np.linspace(0, len(audio) - 1, new_len),
            np.arange(len(audio)),
            audio,
        ).astype(np.float32)
    return audio


def _save_wav_16k_mono(wav_path: Path, samples: np.ndarray) -> None:
    """Save float32 [-1.0, 1.0] samples as 16 kHz mono PCM16 WAV."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    pcm16 = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())


def _generate_synthetic_audio(duration_s: float = 3.0) -> np.ndarray:
    """Generate a 16 kHz speech-band modulated test signal (pipeline/CPU smoke test)."""
    t = np.linspace(0, duration_s, int(SAMPLE_RATE * duration_s), endpoint=False)
    envelope = 0.25 * (0.5 + 0.5 * np.sin(2 * np.pi * 2.5 * t))
    signal = envelope * (
        0.6 * np.sin(2 * np.pi * 220 * t) + 0.4 * np.sin(2 * np.pi * 440 * t)
    )
    return signal.astype(np.float32)


def _compute_partial_intervals(events: list[TranscriptEvent]) -> tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    ts = [ev.timestamp_s for ev in events if not ev.is_final]
    if len(ts) < 2:
        return (None, None, None, None)
    deltas_ms = [(b - a) * 1000.0 for a, b in zip(ts, ts[1:])]
    return (
        float(min(deltas_ms)),
        float(sum(deltas_ms) / len(deltas_ms)),
        float(np.percentile(deltas_ms, 95)),
        float(max(deltas_ms)),
    )


def run_stream_benchmark(
    recognizer: StreamingRecognizer,
    audio: np.ndarray,
    realtime: bool = True,
    reference: Optional[str] = None,
) -> BenchmarkMetrics:
    """Feed an audio array in 30 ms frames and collect Phase 0.2 latency, CPU, and RAM metrics."""
    proc = psutil.Process(os.getpid())
    psutil.cpu_percent(interval=None)

    t0_load = time.perf_counter()
    recognizer.load()
    load_s = time.perf_counter() - t0_load

    events: list[TranscriptEvent] = []
    rss_samples: list[float] = []
    first_speech_ts: Optional[float] = None

    def on_event(ev: TranscriptEvent) -> None:
        events.append(ev)

    recognizer.start(on_event)
    cpu_times_0 = proc.cpu_times()
    t_start = time.perf_counter()

    for idx in range(0, len(audio), FRAME_SAMPLES):
        frame = audio[idx : idx + FRAME_SAMPLES]
        if len(frame) < FRAME_SAMPLES:
            frame = np.pad(frame, (0, FRAME_SAMPLES - len(frame)))
        if first_speech_ts is None:
            frame_rms = float(np.sqrt(np.mean(frame**2)))
            if 20.0 * np.log10(max(frame_rms, 1e-9)) > -40.0:
                first_speech_ts = time.perf_counter()
        recognizer.feed_audio(frame)
        rss_samples.append(proc.memory_info().rss / (1024 * 1024))

        if realtime:
            target_t = t_start + (idx + FRAME_SAMPLES) / SAMPLE_RATE
            sleep_s = target_t - time.perf_counter()
            if sleep_s > 0:
                time.sleep(sleep_s)

    t_end_audio = time.perf_counter()
    final_text = recognizer.finish()
    t_finalized = time.perf_counter()
    cpu_times_1 = proc.cpu_times()
    system_cpu_pct = psutil.cpu_percent(interval=None)
    recognizer.close()

    wall_s = max(t_finalized - t_start, 1e-6)
    proc_cpu_s = (cpu_times_1.user - cpu_times_0.user) + (
        cpu_times_1.system - cpu_times_0.system
    )
    cpu_raw_pct = (proc_cpu_s / wall_s) * 100.0
    cpu_norm_pct = cpu_raw_pct / LOGICAL_CORES

    partial_events = [ev for ev in events if not ev.is_final]
    first_partial_ms = (
        (partial_events[0].timestamp_s - t_start) * 1000.0 if partial_events else None
    )
    first_speech_ms = (
        (first_speech_ts - t_start) * 1000.0 if first_speech_ts is not None else None
    )
    first_partial_from_speech_ms = (
        (partial_events[0].timestamp_s - first_speech_ts) * 1000.0
        if (partial_events and first_speech_ts is not None)
        else None
    )
    p_min, p_mean, p_p95, p_max = _compute_partial_intervals(events)
    revisions = _count_interim_revisions(events)
    stable_ms = _compute_stable_text_ms(events, final_text, t_start)
    finalization_ms = (t_finalized - t_end_audio) * 1000.0
    audio_dur = len(audio) / SAMPLE_RATE

    quality = (
        evaluate_transcript_quality(reference, final_text, revisions)
        if reference
        else None
    )

    return BenchmarkMetrics(
        engine=recognizer.name,
        model_load_s=load_s,
        audio_duration_s=audio_dur,
        mic_open_ms=None,
        mic_start_ms=None,
        first_frame_ms=None,
        first_speech_ms=first_speech_ms,
        first_partial_ms=first_partial_ms,
        first_partial_from_speech_ms=first_partial_from_speech_ms,
        partial_interval_min_ms=p_min,
        partial_interval_mean_ms=p_mean,
        partial_interval_p95_ms=p_p95,
        partial_interval_max_ms=p_max,
        stable_text_ms=stable_ms,
        finalization_ms=finalization_ms,
        partial_updates=len(partial_events),
        interim_word_revisions=revisions,
        rtf=wall_s / max(audio_dur, 1e-6),
        cpu_raw_pct=cpu_raw_pct,
        cpu_norm_pct=cpu_norm_pct,
        system_cpu_pct=system_cpu_pct,
        avg_rss_mb=sum(rss_samples) / max(len(rss_samples), 1),
        peak_rss_mb=max(rss_samples) if rss_samples else 0.0,
        transcript=final_text,
        quality=quality,
    )


def run_mic_session(
    recognizer: StreamingRecognizer,
    save_wav: Optional[Path] = None,
    reference: Optional[str] = None,
) -> BenchmarkMetrics:
    """Interactive live microphone streaming test (press Enter to stop)."""
    import sounddevice as sd

    proc = psutil.Process(os.getpid())
    psutil.cpu_percent(interval=None)

    print(f"\nLoading {recognizer.name} ...")
    t0_load = time.perf_counter()
    recognizer.load()
    load_s = time.perf_counter() - t0_load

    audio_q: queue.Queue[np.ndarray] = queue.Queue()
    recorded_chunks: list[np.ndarray] = []
    rss_samples: list[float] = []
    events: list[TranscriptEvent] = []
    stop_event = threading.Event()
    first_frame_ts: Optional[float] = None
    last_printed = ""

    def on_event(ev: TranscriptEvent) -> None:
        nonlocal last_printed
        events.append(ev)
        tag = "FINAL" if ev.is_final else "LIVE "
        if ev.text != last_printed or ev.is_final:
            last_printed = ev.text
            print(f"\r[{tag}] {ev.text:<80}", end="" if not ev.is_final else "\n", flush=True)

    def audio_cb(indata, frames, time_info, status) -> None:
        nonlocal first_frame_ts
        if first_frame_ts is None:
            first_frame_ts = time.perf_counter()
        if status:
            print(f"\n[audio status] {status}", file=sys.stderr)
        chunk = indata[:, 0].copy()
        audio_q.put(chunk)
        recorded_chunks.append(chunk)

    recognizer.start(on_event)

    t_open_0 = time.perf_counter()
    stream = sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=FRAME_SAMPLES,
        callback=audio_cb,
    )
    t_open_1 = time.perf_counter()

    cpu_times_0 = proc.cpu_times()
    t_start_0 = time.perf_counter()
    stream.start()
    t_start_1 = time.perf_counter()

    print("Listening (16 kHz mono, 30 ms frames). Speak now — press Enter to finish...")

    def wait_enter() -> None:
        input()
        stop_event.set()

    threading.Thread(target=wait_enter, daemon=True).start()

    while not stop_event.is_set():
        try:
            chunk = audio_q.get(timeout=0.05)
            recognizer.feed_audio(chunk)
            rss_samples.append(proc.memory_info().rss / (1024 * 1024))
        except queue.Empty:
            continue

    stream.stop()
    stream.close()
    while not audio_q.empty():
        recognizer.feed_audio(audio_q.get_nowait())

    t_end_audio = time.perf_counter()
    final_text = recognizer.finish()
    t_finalized = time.perf_counter()
    cpu_times_1 = proc.cpu_times()
    system_cpu_pct = psutil.cpu_percent(interval=None)
    recognizer.close()

    if save_wav and recorded_chunks:
        full_audio = np.concatenate(recorded_chunks)
        _save_wav_16k_mono(save_wav, full_audio)
        print(f"\nSaved recording to {save_wav}")

    total_samples = sum(len(c) for c in recorded_chunks)
    audio_dur = total_samples / SAMPLE_RATE
    wall_s = max(t_finalized - t_start_1, 1e-6)
    proc_cpu_s = (cpu_times_1.user - cpu_times_0.user) + (
        cpu_times_1.system - cpu_times_0.system
    )
    cpu_raw_pct = (proc_cpu_s / wall_s) * 100.0
    cpu_norm_pct = cpu_raw_pct / LOGICAL_CORES

    anchor_ts = first_frame_ts if first_frame_ts is not None else t_start_1
    partial_events = [ev for ev in events if not ev.is_final]
    first_partial_ms = (
        (partial_events[0].timestamp_s - anchor_ts) * 1000.0 if partial_events else None
    )
    p_min, p_mean, p_p95, p_max = _compute_partial_intervals(events)
    revisions = _count_interim_revisions(events)
    stable_ms = _compute_stable_text_ms(events, final_text, anchor_ts)
    finalization_ms = (t_finalized - t_end_audio) * 1000.0

    quality = (
        evaluate_transcript_quality(reference, final_text, revisions)
        if reference
        else None
    )

    return BenchmarkMetrics(
        engine=recognizer.name,
        model_load_s=load_s,
        audio_duration_s=audio_dur,
        mic_open_ms=(t_open_1 - t_open_0) * 1000.0,
        mic_start_ms=(t_start_1 - t_start_0) * 1000.0,
        first_frame_ms=(
            (first_frame_ts - t_start_1) * 1000.0 if first_frame_ts else None
        ),
        first_speech_ms=None,
        first_partial_ms=first_partial_ms,
        first_partial_from_speech_ms=None,
        partial_interval_min_ms=p_min,
        partial_interval_mean_ms=p_mean,
        partial_interval_p95_ms=p_p95,
        partial_interval_max_ms=p_max,
        stable_text_ms=stable_ms,
        finalization_ms=finalization_ms,
        partial_updates=len(partial_events),
        interim_word_revisions=revisions,
        rtf=wall_s / max(audio_dur, 1e-6),
        cpu_raw_pct=cpu_raw_pct,
        cpu_norm_pct=cpu_norm_pct,
        system_cpu_pct=system_cpu_pct,
        avg_rss_mb=sum(rss_samples) / max(len(rss_samples), 1),
        peak_rss_mb=max(rss_samples) if rss_samples else 0.0,
        transcript=final_text,
        quality=quality,
    )


def _fmt_ms(val: Optional[float]) -> str:
    return f"{val:.1f} ms" if val is not None else "n/a"


def _print_metrics(m: BenchmarkMetrics) -> None:
    p_cadence = (
        f"min={m.partial_interval_min_ms:.1f}, mean={m.partial_interval_mean_ms:.1f}, "
        f"p95={m.partial_interval_p95_ms:.1f}, max={m.partial_interval_max_ms:.1f} ms"
        if m.partial_interval_mean_ms is not None
        else "n/a"
    )
    print(f"\n=== {m.engine} ===")
    print(f"  Model load time       : {m.model_load_s:.2f} s")
    print(f"  Audio duration        : {m.audio_duration_s:.2f} s")
    if m.mic_open_ms is not None:
        print(f"  Mic stream open       : {_fmt_ms(m.mic_open_ms)}")
        print(f"  Mic capture start     : {_fmt_ms(m.mic_start_ms)}")
        print(f"  First frame delivery  : {_fmt_ms(m.first_frame_ms)}")
    print(f"  First partial (start) : {_fmt_ms(m.first_partial_ms)}  (target < 700 ms)")
    if m.first_partial_from_speech_ms is not None:
        print(f"  First partial (speech): {_fmt_ms(m.first_partial_from_speech_ms)}  (speech onset at {_fmt_ms(m.first_speech_ms)})")
    print(f"  Partial cadence       : {p_cadence}")
    print(f"  Stable text latency   : {_fmt_ms(m.stable_text_ms)}")
    print(f"  Finalization          : {_fmt_ms(m.finalization_ms)}  (target < 500 ms)")
    print(f"  Partial updates       : {m.partial_updates} (interim revisions: {m.interim_word_revisions})")
    print(f"  Wall/Audio ratio      : {m.rtf:.3f}x")
    print(f"  Process CPU (raw/norm): {m.cpu_raw_pct:.1f}% / {m.cpu_norm_pct:.1f}% ({LOGICAL_CORES} logical cores)")
    print(f"  System CPU            : {m.system_cpu_pct:.1f}%")
    print(f"  RAM avg / peak RSS    : {m.avg_rss_mb:.1f} MB / {m.peak_rss_mb:.1f} MB")
    print(f"  Transcript            : {m.transcript!r}")
    if m.quality:
        q = m.quality
        print(f"  WER                   : {q.wer_pct:.1f}%")
        print(f"  Missing words         : {q.missing_words}")
        print(f"  Incorrect (ref->hyp)  : {q.incorrect_pairs}")
        print(f"  Extra/repeated words  : {q.extra_words}")
        print(f"  Punctuation count diff: {q.punctuation_diffs}")


def _build_recognizers(
    engine: str, moonshine_arch: str, sherpa_dir: Optional[str], sherpa_threads: int
) -> list[StreamingRecognizer]:
    recs: list[StreamingRecognizer] = []
    if engine in ("moonshine", "both"):
        recs.append(MoonshineStreamingRecognizer(arch_name=moonshine_arch))
    if engine in ("sherpa", "both"):
        recs.append(
            SherpaStreamingRecognizer(
                model_dir=Path(sherpa_dir) if sherpa_dir else None,
                num_threads=sherpa_threads,
            )
        )
    return recs


def main() -> None:
    parser = argparse.ArgumentParser(description="ORVIX Phase 0.2 Streaming ASR Benchmark")
    parser.add_argument("--mode", choices=["synthetic", "wav", "mic"], default="synthetic")
    parser.add_argument("--engine", choices=["moonshine", "sherpa", "both"], default="both")
    parser.add_argument(
        "--moonshine-arch",
        choices=["tiny-streaming", "small-streaming", "medium-streaming", "base-streaming"],
        default="tiny-streaming",
    )
    parser.add_argument("--sherpa-model-dir", type=str, default=None)
    parser.add_argument("--sherpa-threads", type=int, default=1)
    parser.add_argument("--wav", type=str, default=None, help="Path to 16 kHz WAV file for --mode wav")
    parser.add_argument("--save-wav", type=str, default=None, help="Save mic audio to 16 kHz WAV")
    parser.add_argument("--reference", type=str, default=None, help="Reference transcript text")
    parser.add_argument("--reference-file", type=str, default=None, help="Path to reference transcript file")
    parser.add_argument("--no-realtime", action="store_true", help="Feed WAV/synthetic as fast as CPU allows")
    args = parser.parse_args()

    reference = args.reference
    if args.reference_file:
        reference = Path(args.reference_file).read_text(encoding="utf-8").strip()

    recs = _build_recognizers(
        args.engine, args.moonshine_arch, args.sherpa_model_dir, args.sherpa_threads
    )

    if args.mode == "mic":
        if len(recs) != 1:
            print("Specify --engine moonshine or --engine sherpa for --mode mic.", file=sys.stderr)
            sys.exit(2)
        metrics = run_mic_session(
            recs[0],
            save_wav=Path(args.save_wav) if args.save_wav else None,
            reference=reference,
        )
        _print_metrics(metrics)
        return

    if args.engine == "both":
        for sub_engine in ("moonshine", "sherpa"):
            cmd = [
                sys.executable,
                __file__,
                "--mode",
                args.mode,
                "--engine",
                sub_engine,
                "--moonshine-arch",
                args.moonshine_arch,
                "--sherpa-threads",
                str(args.sherpa_threads),
            ]
            if args.sherpa_model_dir:
                cmd.extend(["--sherpa-model-dir", args.sherpa_model_dir])
            if args.wav:
                cmd.extend(["--wav", args.wav])
            if reference:
                cmd.extend(["--reference", reference])
            if args.no_realtime:
                cmd.append("--no-realtime")
            subprocess.run(cmd, check=True)
        return

    if args.mode == "wav":
        if not args.wav:
            print("--wav <path.wav> is required for --mode wav.", file=sys.stderr)
            sys.exit(2)
        audio = _load_wav_16k_mono(Path(args.wav))
    else:
        audio = _generate_synthetic_audio(duration_s=3.0)

    for rec in recs:
        metrics = run_stream_benchmark(
            rec, audio, realtime=not args.no_realtime, reference=reference
        )
        _print_metrics(metrics)


if __name__ == "__main__":
    main()
