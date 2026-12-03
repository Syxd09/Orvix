"""ORVIX Phase 0.5.1 — Task C (VAD Segmentation) & Task D/E (Hybrid Pipeline Simulation).

Tests:
  Task C:
    - Approach 1: Full utterance -> whisper.cpp
    - Approach 2: VAD-trimmed speech regions (-40 dBFS, 250 ms pad, merge < 800 ms pauses) -> whisper.cpp
    - Approach 3: Short-utterance direct Moonshine vs Whisper final-pass
  Task D & E:
    - Full ORVIX hybrid simulation: Moonshine Small Streaming (30 ms live frames)
      + VAD-trimmed whisper.cpp final pass + deterministic output comparison.
"""

from __future__ import annotations

import dataclasses
import difflib
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_asr import (  # noqa: E402
    LOGICAL_CORES,
    MODELS_DIR,
    SAMPLE_RATE,
    MoonshineStreamingRecognizer,
    _load_wav_16k_mono,
    run_stream_benchmark,
)

V2_DIR = Path(__file__).resolve().parent / "recordings_v2"
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def vad_extract_speech_segments(
    audio: np.ndarray,
    thresh_db: float = -40.0,
    pad_ms: int = 250,
    merge_gap_ms: int = 800,
) -> tuple[np.ndarray, list[tuple[float, float]]]:
    """Extract speech audio with generous padding; never split mid-word or short pauses."""
    frame_len = int(SAMPLE_RATE * 30 / 1000)
    n_frames = len(audio) // frame_len
    if n_frames == 0:
        return audio, [(0.0, len(audio) / SAMPLE_RATE)]

    frames = audio[: n_frames * frame_len].reshape(n_frames, frame_len)
    fdb = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(frames**2, axis=1)), 1e-9))
    active = fdb > thresh_db
    if not np.any(active):
        return audio, [(0.0, len(audio) / SAMPLE_RATE)]

    pad_frames = max(1, pad_ms // 30)
    gap_frames = max(1, merge_gap_ms // 30)

    # Find raw active spans
    spans: list[list[int]] = []
    in_span = False
    start = 0
    for i, flag in enumerate(active):
        if flag and not in_span:
            start = max(0, i - pad_frames)
            in_span = True
        elif not flag and in_span:
            end = min(n_frames, i + pad_frames)
            spans.append([start, end])
            in_span = False
    if in_span:
        spans.append([start, n_frames])

    # Merge close spans
    merged: list[list[int]] = [spans[0]]
    for s, e in spans[1:]:
        if s - merged[-1][1] <= gap_frames:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    chunks = [audio[s * frame_len : e * frame_len] for s, e in merged]
    sec_spans = [(round(s * 0.03, 2), round(e * 0.03, 2)) for s, e in merged]
    return np.concatenate(chunks), sec_spans


def deterministic_compare(moonshine_text: str, whisper_text: str) -> dict:
    """Deterministic comparison between live Moonshine and final Whisper outputs."""
    mw = re.findall(r"[a-z0-9']+", moonshine_text.lower())
    ww = re.findall(r"[a-z0-9']+", whisper_text.lower())
    sm = difflib.SequenceMatcher(a=mw, b=ww)
    return {
        "similarity_ratio": round(sm.ratio(), 3),
        "moonshine_words": len(mw),
        "whisper_words": len(ww),
        "moonshine_text": moonshine_text,
        "whisper_text": whisper_text,
    }


def main() -> None:
    from pywhispercpp.model import Model

    wav_paths = sorted(V2_DIR.glob("*.wav"))
    models_dir = str(MODELS_DIR / "whispercpp")
    proc = psutil.Process(os.getpid())

    w_base = Model("base.en-q5_1", models_dir=models_dir, n_threads=4, print_realtime=False, print_progress=False)
    w_tiny = Model("tiny.en-q5_1", models_dir=models_dir, n_threads=4, print_realtime=False, print_progress=False)
    if wav_paths:
        w_base.transcribe(_load_wav_16k_mono(wav_paths[0]))
        w_tiny.transcribe(_load_wav_16k_mono(wav_paths[0]))

    results: list[dict] = []
    print("=== Phase 0.5.1 VAD & Hybrid Pipeline Simulation ===")

    for wav in wav_paths:
        sid = wav.stem
        audio = _load_wav_16k_mono(wav)
        dur_s = len(audio) / SAMPLE_RATE
        vad_audio, spans = vad_extract_speech_segments(audio)
        vad_dur_s = len(vad_audio) / SAMPLE_RATE

        # Live streaming pass (Moonshine Small Streaming)
        rec = MoonshineStreamingRecognizer(arch_name="small-streaming")
        m_live = run_stream_benchmark(rec, audio, realtime=True)

        # Approach 1 (Full audio) vs Approach 2 (VAD-trimmed) on base.en and tiny.en
        t0 = time.perf_counter()
        base_full = " ".join(s.text.strip() for s in w_base.transcribe(audio)).strip()
        base_full_ms = (time.perf_counter() - t0) * 1000.0

        t0 = time.perf_counter()
        base_vad = " ".join(s.text.strip() for s in w_base.transcribe(vad_audio)).strip()
        base_vad_ms = (time.perf_counter() - t0) * 1000.0

        t0 = time.perf_counter()
        tiny_full = " ".join(s.text.strip() for s in w_tiny.transcribe(audio)).strip()
        tiny_full_ms = (time.perf_counter() - t0) * 1000.0

        t0 = time.perf_counter()
        tiny_vad = " ".join(s.text.strip() for s in w_tiny.transcribe(vad_audio)).strip()
        tiny_vad_ms = (time.perf_counter() - t0) * 1000.0

        rss_mb = proc.memory_info().rss / (1024 * 1024)
        bucket = "short (<6s)" if dur_s < 6.0 else ("long (>15s)" if dur_s > 15.0 else "normal (6-15s)")

        print(f"\n[{sid}] ({bucket}, raw={dur_s:.2f}s, vad={vad_dur_s:.2f}s, spans={spans})")
        print(
            f"  Live Moonshine: 1st(speech)={m_live.first_partial_from_speech_ms or 0:.1f}ms, "
            f"final={m_live.finalization_ms:.1f}ms, cpu={m_live.cpu_norm_pct:.1f}%, text={m_live.transcript!r}"
        )
        print(f"  Whisper base.en : full={base_full_ms:.0f}ms ({base_full!r}) | vad={base_vad_ms:.0f}ms ({base_vad!r})")
        print(f"  Whisper tiny.en : full={tiny_full_ms:.0f}ms ({tiny_full!r}) | vad={tiny_vad_ms:.0f}ms ({tiny_vad!r})")

        results.append(
            {
                "scenario": sid,
                "bucket": bucket,
                "raw_duration_s": round(dur_s, 2),
                "vad_duration_s": round(vad_dur_s, 2),
                "vad_spans_s": spans,
                "moonshine_live": {
                    "first_partial_from_speech_ms": m_live.first_partial_from_speech_ms,
                    "partial_interval_mean_ms": m_live.partial_interval_mean_ms,
                    "stable_text_ms": m_live.stable_text_ms,
                    "finalization_ms": m_live.finalization_ms,
                    "interim_word_revisions": m_live.interim_word_revisions,
                    "cpu_norm_pct": m_live.cpu_norm_pct,
                    "peak_rss_mb": m_live.peak_rss_mb,
                    "transcript": m_live.transcript,
                },
                "whisper_base_full_ms": round(base_full_ms, 1),
                "whisper_base_vad_ms": round(base_vad_ms, 1),
                "whisper_tiny_full_ms": round(tiny_full_ms, 1),
                "whisper_tiny_vad_ms": round(tiny_vad_ms, 1),
                "compare_base_vad": deterministic_compare(m_live.transcript, base_vad),
                "compare_tiny_vad": deterministic_compare(m_live.transcript, tiny_vad),
                "process_rss_mb": round(rss_mb, 1),
            }
        )

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / "phase051_vad_and_hybrid.json"
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved -> {out}")


if __name__ == "__main__":
    main()
