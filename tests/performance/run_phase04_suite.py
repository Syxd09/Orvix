"""ORVIX Phase 0.4 — Corrected Dataset & Dual-Run Moonshine Evaluation Suite.

Uses tests/performance/recordings_v2/ so original Phase 0.3 recordings and
references in tests/performance/recordings/ are preserved untouched.

Usage:
  # Re-record 02_technical_vocab / 04_two_min_continuous (>=120s) and verify verbatim refs
  python tests/performance/run_phase04_suite.py --repair

  # Run Small vs Tiny twice on all manually verified recordings in recordings_v2/
  python tests/performance/run_phase04_suite.py --evaluate
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import queue
import shutil
import sys
import threading
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_asr import (  # noqa: E402
    FRAME_SAMPLES,
    SAMPLE_RATE,
    BenchmarkMetrics,
    MoonshineStreamingRecognizer,
    _load_wav_16k_mono,
    _save_wav_16k_mono,
    run_stream_benchmark,
)

V1_DIR = Path(__file__).resolve().parent / "recordings"
V2_DIR = Path(__file__).resolve().parent / "recordings_v2"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
MANIFEST_PATH = V2_DIR / "manifest.json"

TECH_REQUIRED_TERMS = [
    "TypeScript", "Electron", "WASAPI", "OAuth", "Kubernetes", "PostgreSQL", "API", "JSON"
]

SCENARIOS: list[tuple[str, str, float]] = [
    ("01_indian_english", "Natural Indian English speech", 0.0),
    ("02_technical_vocab", "Technical terms: TypeScript, Electron, WASAPI, OAuth, Kubernetes, PostgreSQL, API, JSON", 0.0),
    ("03_quiet_speech", "Quiet / low-volume speech", 0.0),
    ("04_two_min_continuous", "Continuous dictation (>= 120s) with natural pauses and technical/workflow terms", 120.0),
    ("05_mid_sentence_pauses", "Multi-clause sentence with 1-2s mid-sentence pauses", 0.0),
    ("06_background_noise", "Speech with background noise", 0.0),
    ("07_repeated_corrections", "Repeated words and spoken self-corrections", 0.0),
    ("08_fast_short_phrases", "Fast speech and short command-like phrases", 0.0),
]


def _wav_duration_s(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        return wf.getnframes() / wf.getframerate()


def _record_wav(wav_path: Path, min_dur_s: float) -> float:
    audio_q: queue.Queue[np.ndarray] = queue.Queue()
    stop_ev = threading.Event()

    def cb(indata, frames, ti, st) -> None:
        audio_q.put(indata[:, 0].copy())

    def wait_enter() -> None:
        input("Recording... press Enter to stop.\n")
        stop_ev.set()

    chunks: list[np.ndarray] = []
    threading.Thread(target=wait_enter, daemon=True).start()
    with sd.InputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=FRAME_SAMPLES, callback=cb
    ):
        while not stop_ev.is_set():
            try:
                chunks.append(audio_q.get(timeout=0.05))
            except queue.Empty:
                continue
    while not audio_q.empty():
        chunks.append(audio_q.get_nowait())

    if not chunks:
        return 0.0
    audio = np.concatenate(chunks)
    _save_wav_16k_mono(wav_path, audio)
    dur = len(audio) / SAMPLE_RATE
    print(f"Saved -> {wav_path} (duration={dur:.2f}s)")
    if min_dur_s > 0 and dur < min_dur_s:
        print(f"WARNING: Duration {dur:.2f}s is below required {min_dur_s:.0f}s!", file=sys.stderr)
    return dur


def repair_dataset() -> None:
    V2_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict] = (
        json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if MANIFEST_PATH.exists()
        else {}
    )

    for sid, desc, min_dur in SCENARIOS:
        v2_wav = V2_DIR / f"{sid}.wav"
        v2_ref = V2_DIR / f"{sid}.ref.txt"
        v1_wav = V1_DIR / f"{sid}.wav"
        v1_ref = V1_DIR / f"{sid}.ref.txt"

        if not v2_wav.exists() and v1_wav.exists():
            shutil.copy2(v1_wav, v2_wav)
        if not v2_ref.exists() and v1_ref.exists():
            shutil.copy2(v1_ref, v2_ref)

        dur = _wav_duration_s(v2_wav) if v2_wav.exists() else 0.0
        entry = manifest.get(sid, {"manually_verified": False})
        print(f"\n=== {sid} (dur={dur:.2f}s, verified={entry.get('manually_verified')}) ===")
        print(f"  Purpose: {desc}")
        if v2_ref.exists():
            print(f"  Current ref: {v2_ref.read_text(encoding='utf-8').strip()!r}")

        choice = input("Action: [r]e-record wav, [v]erify/edit ref only, [s]kip: ").strip().lower()
        if choice == "r":
            _record_wav(v2_wav, min_dur)
            ref_text = input("Enter complete verbatim reference transcript (use [unintelligible] if unclear): ").strip()
            v2_ref.write_text(ref_text, encoding="utf-8")
            manifest[sid] = {"manually_verified": bool(ref_text), "duration_s": round(_wav_duration_s(v2_wav), 2)}
        elif choice == "v":
            ref_text = input("Enter complete verbatim reference transcript: ").strip()
            if ref_text:
                v2_ref.write_text(ref_text, encoding="utf-8")
                manifest[sid] = {"manually_verified": True, "duration_s": round(dur, 2)}

    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nSaved manifest -> {MANIFEST_PATH}")


def evaluate_dataset(repeats: int = 2) -> None:
    if not MANIFEST_PATH.exists():
        print("No recordings_v2/manifest.json found. Run --repair first.", file=sys.stderr)
        sys.exit(1)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    verified = [
        (sid, V2_DIR / f"{sid}.wav", V2_DIR / f"{sid}.ref.txt")
        for sid, _, _ in SCENARIOS
        if manifest.get(sid, {}).get("manually_verified")
        and (V2_DIR / f"{sid}.wav").exists()
        and (V2_DIR / f"{sid}.ref.txt").exists()
    ]
    if not verified:
        print("No manually verified recordings in recordings_v2/. Run --repair first.", file=sys.stderr)
        sys.exit(1)

    all_runs: list[dict] = []
    for run_idx in range(1, repeats + 1):
        print(f"\n#################### PASS {run_idx}/{repeats} ####################")
        for sid, wav_path, ref_path in verified:
            audio = _load_wav_16k_mono(wav_path)
            ref = ref_path.read_text(encoding="utf-8").strip()
            print(f"\n--- {sid} ({len(audio)/SAMPLE_RATE:.2f}s) ---")
            for arch in ("small-streaming", "tiny-streaming"):
                rec = MoonshineStreamingRecognizer(arch_name=arch)
                m: BenchmarkMetrics = run_stream_benchmark(rec, audio, realtime=True, reference=ref)
                q = m.quality
                wer = f"{q.wer_pct:.1f}%" if q else "n/a"
                print(
                    f"  [{arch}] WER={wer} | 1st(start)={m.first_partial_ms:.1f}ms | "
                    f"1st(speech)={m.first_partial_from_speech_ms or 0:.1f}ms | "
                    f"final={m.finalization_ms:.1f}ms | cpu={m.cpu_norm_pct:.1f}% | "
                    f"peakRAM={m.peak_rss_mb:.1f}MB | rtf={m.rtf:.3f}x"
                )
                row = dataclasses.asdict(m)
                row["scenario"] = sid
                row["pass"] = run_idx
                all_runs.append(row)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / "phase04_verified_eval.json"
    out.write_text(json.dumps(all_runs, indent=2), encoding="utf-8")
    print(f"\nSaved Phase 0.4 verified results -> {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description="ORVIX Phase 0.4 Corrected Dataset Suite")
    parser.add_argument("--repair", action="store_true", help="Re-record / verify transcripts in recordings_v2/")
    parser.add_argument("--evaluate", action="store_true", help="Evaluate verified recordings twice")
    args = parser.parse_args()
    if not args.repair and not args.evaluate:
        parser.print_help()
        sys.exit(2)
    if args.repair:
        repair_dataset()
    if args.evaluate:
        evaluate_dataset(repeats=2)


if __name__ == "__main__":
    main()
