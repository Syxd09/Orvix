"""ORVIX Phase 0.5.1 — Task B: Compare whisper.cpp models (base.en-q5_1 vs tiny.en-q5_1).

Runs CPU-only, n_threads=4, 1 warm-up + 2 measured passes per recording on
identical WAVs in tests/performance/recordings_v2/. Computes WER only for
manually_verified references in manifest.json.
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_asr import (  # noqa: E402
    LOGICAL_CORES,
    MODELS_DIR,
    SAMPLE_RATE,
    _load_wav_16k_mono,
    evaluate_transcript_quality,
)

V2_DIR = Path(__file__).resolve().parent / "recordings_v2"
MANIFEST_PATH = V2_DIR / "manifest.json"
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def benchmark_model(model_name: str, repeats: int = 2) -> list[dict]:
    from pywhispercpp.model import Model

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    wav_paths = sorted(V2_DIR.glob("*.wav"))
    models_dir = MODELS_DIR / "whispercpp"
    models_dir.mkdir(parents=True, exist_ok=True)

    proc = psutil.Process(os.getpid())
    t0 = time.perf_counter()
    model = Model(
        model_name,
        models_dir=str(models_dir),
        n_threads=4,
        print_realtime=False,
        print_progress=False,
    )
    load_s = time.perf_counter() - t0

    bin_path = models_dir / f"ggml-{model_name}.bin"
    bin_mb = bin_path.stat().st_size / (1024 * 1024) if bin_path.exists() else 0.0
    print(f"\n[{model_name}] file={bin_path.name} ({bin_mb:.1f} MB), load={load_s:.2f}s")

    # Separate warm-up run
    if wav_paths:
        model.transcribe(str(wav_paths[0]))

    rows: list[dict] = []
    for p in range(1, repeats + 1):
        for wav in wav_paths:
            sid = wav.stem
            entry = manifest.get(sid, {})
            verified = bool(entry.get("manually_verified", False))
            ref_path = wav.with_suffix(".ref.txt")
            ref = ref_path.read_text(encoding="utf-8").strip() if (verified and ref_path.exists()) else ""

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
            q = evaluate_transcript_quality(ref, text, 0) if (verified and ref) else None
            wer_str = f"{q.wer_pct:.1f}%" if q else "excluded (unverified)"

            print(
                f"  [pass {p}] {sid:24s} | proc={wall_s:5.2f}s | rtf={wall_s/dur:.3f}x | "
                f"cpu={cpu_raw/LOGICAL_CORES:4.1f}% | rss={rss_mb:5.1f}MB | WER={wer_str} | {text!r}"
            )
            rows.append(
                {
                    "model": model_name,
                    "model_file": bin_path.name,
                    "model_size_mb": round(bin_mb, 2),
                    "execution_mode": "batch",
                    "n_threads": 4,
                    "scenario": sid,
                    "pass": p,
                    "model_load_s": round(load_s, 3),
                    "audio_duration_s": round(dur, 2),
                    "processing_time_s": round(wall_s, 3),
                    "rtf": round(wall_s / dur, 4),
                    "cpu_raw_pct": round(cpu_raw, 2),
                    "cpu_norm_pct": round(cpu_raw / LOGICAL_CORES, 2),
                    "peak_rss_mb": round(rss_mb, 2),
                    "manually_verified_ref": verified,
                    "transcript": text,
                    "quality": dataclasses.asdict(q) if q else None,
                }
            )
    return rows


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in ("base.en-q5_1", "tiny.en-q5_1"):
        rows = benchmark_model(sys.argv[1], repeats=2)
        out = RESULTS_DIR / f"phase051_whisper_{sys.argv[1]}.json"
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        return

    merged: list[dict] = []
    for m in ("base.en-q5_1", "tiny.en-q5_1"):
        subprocess.run([sys.executable, __file__, m], check=True)
        part = RESULTS_DIR / f"phase051_whisper_{m}.json"
        merged.extend(json.loads(part.read_text(encoding="utf-8")))

    out_path = RESULTS_DIR / "phase051_whisper_comparison.json"
    out_path.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    print(f"\nSaved -> {out_path} ({len(merged)} rows)")


if __name__ == "__main__":
    main()
