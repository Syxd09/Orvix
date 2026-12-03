"""ORVIX Phase 0.5 — Standardized 4-Engine Local ASR Benchmark.

Separately benchmarks:
  Genuine Streaming (30 ms real-time 16 kHz mono frames):
    - moonshine-small : Moonshine Voice small-streaming (MIT)
    - sherpa-2023     : sherpa-onnx-streaming-zipformer-en-2023-06-26 INT8 (Apache-2.0, threads=1)

  Batch / Non-Streaming (controlled CPU threads, full-clip processing):
    - faster-whisper  : faster-whisper base.en INT8 (MIT, cpu_threads=4)
    - whisper-cpp     : pywhispercpp base.en-q5_1 (MIT, n_threads=4)

Each engine runs in an isolated subprocess to prevent ONNX Runtime DLL conflicts.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path
from typing import Optional

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_asr import (  # noqa: E402
    LOGICAL_CORES,
    MODELS_DIR,
    SAMPLE_RATE,
    MoonshineStreamingRecognizer,
    SherpaStreamingRecognizer,
    _load_wav_16k_mono,
    evaluate_transcript_quality,
    run_stream_benchmark,
)

V2_DIR = Path(__file__).resolve().parent / "recordings_v2"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

SHERPA_2023_NAME = "sherpa-onnx-streaming-zipformer-en-2023-06-26"
SHERPA_2023_URL = (
    f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{SHERPA_2023_NAME}.tar.bz2"
)


def ensure_sherpa_2023() -> Path:
    target = MODELS_DIR / "sherpa" / SHERPA_2023_NAME
    if target.exists() and any(target.glob("*.onnx")):
        return target
    (MODELS_DIR / "sherpa").mkdir(parents=True, exist_ok=True)
    archive = MODELS_DIR / "sherpa" / f"{SHERPA_2023_NAME}.tar.bz2"
    print(f"Downloading {SHERPA_2023_NAME} ...")
    urllib.request.urlretrieve(SHERPA_2023_URL, archive)
    with tarfile.open(archive, "r:bz2") as tar:
        tar.extractall(MODELS_DIR / "sherpa", filter="data")
    archive.unlink(missing_ok=True)
    return target


def run_batch_faster_whisper(wav_paths: list[Path], repeats: int) -> list[dict]:
    from faster_whisper import WhisperModel

    proc = psutil.Process(os.getpid())
    t0 = time.perf_counter()
    model = WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=4)
    load_s = time.perf_counter() - t0
    print(f"[faster-whisper base.en int8] loaded in {load_s:.2f}s")

    # Warm-up on first clip (pass numpy float32 array to avoid PyAV container issues)
    if wav_paths:
        segs, _ = model.transcribe(_load_wav_16k_mono(wav_paths[0]), beam_size=1, vad_filter=False)
        list(segs)

    rows: list[dict] = []
    for p in range(1, repeats + 1):
        for wav in wav_paths:
            ref_path = wav.with_suffix(".ref.txt")
            ref = ref_path.read_text(encoding="utf-8").strip() if ref_path.exists() else ""
            audio = _load_wav_16k_mono(wav)
            dur = len(audio) / SAMPLE_RATE

            c0 = proc.cpu_times()
            w0 = time.perf_counter()
            segs, _ = model.transcribe(audio, beam_size=1, vad_filter=False)
            text = " ".join(s.text.strip() for s in segs).strip()
            w1 = time.perf_counter()
            c1 = proc.cpu_times()

            wall_s = max(w1 - w0, 1e-6)
            cpu_raw = ((c1.user - c0.user) + (c1.system - c0.system)) / wall_s * 100.0
            rss_mb = proc.memory_info().rss / (1024 * 1024)
            q = evaluate_transcript_quality(ref, text, 0) if ref else None
            wer_str = f"{q.wer_pct:.1f}%" if q else "n/a"
            print(
                f"  [pass {p}] {wav.stem:24s} | proc={wall_s:.2f}s | rtf={wall_s/dur:.3f}x | "
                f"cpu={cpu_raw/LOGICAL_CORES:.1f}% | rss={rss_mb:.1f}MB | WER={wer_str} | {text!r}"
            )
            rows.append(
                {
                    "engine": "faster-whisper (base.en, int8, threads=4)",
                    "mode": "batch",
                    "scenario": wav.stem,
                    "pass": p,
                    "model_load_s": load_s,
                    "audio_duration_s": dur,
                    "processing_time_s": wall_s,
                    "rtf": wall_s / dur,
                    "cpu_raw_pct": cpu_raw,
                    "cpu_norm_pct": cpu_raw / LOGICAL_CORES,
                    "peak_rss_mb": rss_mb,
                    "transcript": text,
                    "quality": dataclasses.asdict(q) if q else None,
                }
            )
    return rows


def run_batch_whisper_cpp(wav_paths: list[Path], repeats: int) -> list[dict]:
    from pywhispercpp.model import Model

    proc = psutil.Process(os.getpid())
    models_cache = str(MODELS_DIR / "whispercpp")
    (MODELS_DIR / "whispercpp").mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    model = Model("base.en-q5_1", models_dir=models_cache, n_threads=4, print_realtime=False, print_progress=False)
    load_s = time.perf_counter() - t0
    print(f"[whisper.cpp base.en-q5_1] loaded in {load_s:.2f}s")

    if wav_paths:
        model.transcribe(str(wav_paths[0]))

    rows: list[dict] = []
    for p in range(1, repeats + 1):
        for wav in wav_paths:
            ref_path = wav.with_suffix(".ref.txt")
            ref = ref_path.read_text(encoding="utf-8").strip() if ref_path.exists() else ""
            audio = _load_wav_16k_mono(wav)
            dur = len(audio) / SAMPLE_RATE

            c0 = proc.cpu_times()
            w0 = time.perf_counter()
            segs = model.transcribe(str(wav))
            text = " ".join(s.text.strip() for s in segs).strip()
            w1 = time.perf_counter()
            c1 = proc.cpu_times()

            wall_s = max(w1 - w0, 1e-6)
            cpu_raw = ((c1.user - c0.user) + (c1.system - c0.system)) / wall_s * 100.0
            rss_mb = proc.memory_info().rss / (1024 * 1024)
            q = evaluate_transcript_quality(ref, text, 0) if ref else None
            wer_str = f"{q.wer_pct:.1f}%" if q else "n/a"
            print(
                f"  [pass {p}] {wav.stem:24s} | proc={wall_s:.2f}s | rtf={wall_s/dur:.3f}x | "
                f"cpu={cpu_raw/LOGICAL_CORES:.1f}% | rss={rss_mb:.1f}MB | WER={wer_str} | {text!r}"
            )
            rows.append(
                {
                    "engine": "whisper.cpp (base.en-q5_1, threads=4)",
                    "mode": "batch",
                    "scenario": wav.stem,
                    "pass": p,
                    "model_load_s": load_s,
                    "audio_duration_s": dur,
                    "processing_time_s": wall_s,
                    "rtf": wall_s / dur,
                    "cpu_raw_pct": cpu_raw,
                    "cpu_norm_pct": cpu_raw / LOGICAL_CORES,
                    "peak_rss_mb": rss_mb,
                    "transcript": text,
                    "quality": dataclasses.asdict(q) if q else None,
                }
            )
    return rows


def run_streaming_engine(engine_key: str, wav_paths: list[Path], repeats: int) -> list[dict]:
    sherpa_dir = ensure_sherpa_2023() if engine_key == "sherpa-2023" else None
    rows: list[dict] = []
    for p in range(1, repeats + 1):
        print(f"\n--- [{engine_key}] pass {p}/{repeats} ---")
        for wav in wav_paths:
            ref_path = wav.with_suffix(".ref.txt")
            ref = ref_path.read_text(encoding="utf-8").strip() if ref_path.exists() else None
            ref = ref if ref else None
            audio = _load_wav_16k_mono(wav)
            rec = (
                MoonshineStreamingRecognizer(arch_name="small-streaming")
                if engine_key == "moonshine-small"
                else SherpaStreamingRecognizer(model_dir=sherpa_dir, num_threads=1)
            )
            m = run_stream_benchmark(rec, audio, realtime=True, reference=ref)
            wer_str = f"{m.quality.wer_pct:.1f}%" if m.quality else "n/a"
            print(
                f"  {wav.stem:24s} | 1st(speech)={m.first_partial_from_speech_ms or 0:6.1f}ms | "
                f"final={m.finalization_ms:5.1f}ms | cpu={m.cpu_norm_pct:4.1f}% | "
                f"peakRAM={m.peak_rss_mb:5.1f}MB | rtf={m.rtf:.3f}x | WER={wer_str} | {m.transcript!r}"
            )
            row = dataclasses.asdict(m)
            row["mode"] = "streaming"
            row["scenario"] = wav.stem
            row["pass"] = p
            if engine_key == "sherpa-2023":
                row["engine"] = f"sherpa-onnx ({SHERPA_2023_NAME}, int8, threads=1)"
            rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="ORVIX Phase 0.5 4-Engine Benchmark")
    parser.add_argument(
        "--engine",
        choices=["all", "moonshine-small", "sherpa-2023", "faster-whisper", "whisper-cpp"],
        default="all",
    )
    parser.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args()

    wav_paths = sorted(V2_DIR.glob("*.wav"))
    if not wav_paths:
        print(f"No WAV files found in {V2_DIR}", file=sys.stderr)
        sys.exit(1)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    if args.engine == "all":
        all_rows: list[dict] = []
        for eng in ("moonshine-small", "sherpa-2023", "faster-whisper", "whisper-cpp"):
            out_part = RESULTS_DIR / f"phase05_{eng}.json"
            subprocess.run(
                [sys.executable, __file__, "--engine", eng, "--repeats", str(args.repeats)],
                check=True,
            )
            all_rows.extend(json.loads(out_part.read_text(encoding="utf-8")))
        merged = RESULTS_DIR / "phase05_results.json"
        merged.write_text(json.dumps(all_rows, indent=2), encoding="utf-8")
        print(f"\nMerged all 4 engines -> {merged}")
        return

    if args.engine in ("moonshine-small", "sherpa-2023"):
        rows = run_streaming_engine(args.engine, wav_paths, args.repeats)
    elif args.engine == "faster-whisper":
        rows = run_batch_faster_whisper(wav_paths, args.repeats)
    else:
        rows = run_batch_whisper_cpp(wav_paths, args.repeats)

    out_file = RESULTS_DIR / f"phase05_{args.engine}.json"
    out_file.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Saved -> {out_file}")


if __name__ == "__main__":
    main()
