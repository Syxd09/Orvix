"""ORVIX Phase 0.3 — Human-Speech Recording & Dual-Model Evaluation Suite.

Records or loads the 8 real-microphone scenarios under tests/performance/recordings/
and compares Moonshine Voice small-streaming vs tiny-streaming on identical audio:
  1. 01_indian_english       - Natural Indian English
  2. 02_technical_vocab      - Technical terminology and acronyms
  3. 03_quiet_speech         - Quiet speech
  4. 04_two_min_continuous   - Two-minute continuous dictation
  5. 05_mid_sentence_pauses  - Mid-sentence pauses
  6. 06_background_noise     - Background noise
  7. 07_repeated_corrections - Repeated words and corrections
  8. 08_fast_short_phrases   - Fast speech and short phrases

Usage:
  # Interactive recording (saves <id>.wav and <id>.ref.txt)
  python tests/performance/run_phase03_suite.py --record

  # Evaluate all recorded scenarios on small-streaming and tiny-streaming
  python tests/performance/run_phase03_suite.py --evaluate
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import queue
import sys
import threading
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

RECORDINGS_DIR = Path(__file__).resolve().parent / "recordings"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

SCENARIOS: list[tuple[str, str]] = [
    ("01_indian_english", "Natural Indian English speech (10-20s)"),
    ("02_technical_vocab", "Technical terminology and acronyms (TypeScript, WASAPI, OAuth, Kubernetes, etc.)"),
    ("03_quiet_speech", "Quiet / low-volume speech (10-15s)"),
    ("04_two_min_continuous", "Two-minute continuous dictation (~120s)"),
    ("05_mid_sentence_pauses", "Speech with 1-2s mid-sentence pauses"),
    ("06_background_noise", "Speech with ambient/fan/room background noise"),
    ("07_repeated_corrections", "Repeated words and self-corrections"),
    ("08_fast_short_phrases", "Fast speech and short command-like phrases"),
]


def record_scenarios() -> None:
    """Interactively record each missing scenario and save its reference transcript."""
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    for sid, desc in SCENARIOS:
        wav_path = RECORDINGS_DIR / f"{sid}.wav"
        ref_path = RECORDINGS_DIR / f"{sid}.ref.txt"
        if wav_path.exists() and ref_path.exists():
            print(f"[skip] {sid} already exists.")
            continue

        print(f"\n--- Scenario: {sid} ---\n  {desc}")
        ans = input("Press Enter to start recording (or 's' to skip): ").strip().lower()
        if ans == "s":
            continue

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
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=FRAME_SAMPLES,
            callback=cb,
        ):
            while not stop_ev.is_set():
                try:
                    chunks.append(audio_q.get(timeout=0.05))
                except queue.Empty:
                    continue
        while not audio_q.empty():
            chunks.append(audio_q.get_nowait())

        if not chunks:
            print("No audio captured; skipping.")
            continue
        _save_wav_16k_mono(wav_path, np.concatenate(chunks))
        print(f"Saved audio -> {wav_path}")

        ref_text = input("Enter exact manually verified reference transcript: ").strip()
        ref_path.write_text(ref_text, encoding="utf-8")
        print(f"Saved reference -> {ref_path}")


def evaluate_scenarios() -> None:
    """Run small-streaming and tiny-streaming on all recorded scenarios."""
    if not RECORDINGS_DIR.exists():
        print(f"No recordings directory found at {RECORDINGS_DIR}", file=sys.stderr)
        sys.exit(1)

    pairs: list[tuple[str, Path, Path]] = []
    for sid, _ in SCENARIOS:
        wav_path = RECORDINGS_DIR / f"{sid}.wav"
        ref_path = RECORDINGS_DIR / f"{sid}.ref.txt"
        if wav_path.exists() and ref_path.exists():
            pairs.append((sid, wav_path, ref_path))

    if not pairs:
        print("No <scenario>.wav + <scenario>.ref.txt pairs found in tests/performance/recordings/.", file=sys.stderr)
        sys.exit(1)

    all_results: list[dict] = []
    for sid, wav_path, ref_path in pairs:
        audio = _load_wav_16k_mono(wav_path)
        reference = ref_path.read_text(encoding="utf-8").strip()
        print(f"\n================ {sid} ({len(audio)/SAMPLE_RATE:.2f}s) ================")
        for arch in ("small-streaming", "tiny-streaming"):
            rec = MoonshineStreamingRecognizer(arch_name=arch)
            m: BenchmarkMetrics = run_stream_benchmark(rec, audio, realtime=True, reference=reference)
            q = m.quality
            wer = f"{q.wer_pct:.1f}%" if q else "n/a"
            print(
                f"  [{arch}] WER={wer} | 1st={m.first_partial_ms:.1f}ms | "
                f"stable={m.stable_text_ms:.1f}ms | final={m.finalization_ms:.1f}ms | "
                f"cpu={m.cpu_norm_pct:.1f}% | peakRAM={m.peak_rss_mb:.1f}MB | rtf={m.rtf:.3f}x"
            )
            if q:
                print(
                    f"    subs={len(q.incorrect_pairs)} {q.incorrect_pairs}, "
                    f"del={len(q.missing_words)} {q.missing_words}, "
                    f"ins={len(q.extra_words)} {q.extra_words}, "
                    f"punct_diff={q.punctuation_diffs}, revisions={q.interim_word_revisions}"
                )
            row = dataclasses.asdict(m)
            row["scenario"] = sid
            all_results.append(row)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = RESULTS_DIR / "phase03_summary.json"
    out_file.write_text(json.dumps(all_results, indent=2), encoding="utf-8")
    print(f"\nSaved Phase 0.3 results -> {out_file}")


def main() -> None:
    parser = argparse.ArgumentParser(description="ORVIX Phase 0.3 Human-Speech Suite")
    parser.add_argument("--record", action="store_true", help="Interactively record scenarios")
    parser.add_argument("--evaluate", action="store_true", help="Evaluate recorded scenarios")
    args = parser.parse_args()

    if not args.record and not args.evaluate:
        parser.print_help()
        sys.exit(2)
    if args.record:
        record_scenarios()
    if args.evaluate:
        evaluate_scenarios()


if __name__ == "__main__":
    main()
