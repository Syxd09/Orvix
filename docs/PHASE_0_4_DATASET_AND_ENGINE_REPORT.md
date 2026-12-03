# ORVIX — Phase 0.4: Dataset Integrity and Speech Engine Investigation

**Date:** December 3, 2026  
**Phase 0 Status:** **HOLD — DO NOT START PHASE 1**

---

## 1. Dataset Integrity Findings

Read-only audit of `tests/performance/recordings/` (original WAVs and `.ref.txt` preserved untouched; audit saved to [phase04_audio_audit.json](file:///d:/Orviz/tests/performance/results/phase04_audio_audit.json)):

1. **Incomplete reference transcripts:**
   - `07_repeated_corrections`: `13.92 s` audio (`10.14 s` active speech) has only `6` reference words (`0.59 words/active-sec`); speaker repeated/corrected `"Windows settings, privacy and security..."` which was omitted from `.ref.txt`, artificially inflating insertion counts.
   - `01_indian_english`: `9.78 s` audio (`4.89 s` active speech) has only `5` reference words (`1.02 words/active-sec`).
   - `03_quiet_speech`: `8.01 s` audio (`3.72 s` active speech) has only `3` reference words (`0.81 words/active-sec`).
2. **Scenario mismatches & duration gaps:**
   - `02_technical_vocab`: `.ref.txt` is `"hi there is it working good"` — **0 technical acronyms** (`TypeScript`, `Electron`, `WASAPI`, `OAuth`, `Kubernetes`, `PostgreSQL`, `API`, `JSON` were not tested).
   - `04_two_min_continuous`: Actual duration is **42.42 s** (below the 120 s requirement).
   - `05_mid_sentence_pauses`: Only **1.20 s** total with `0 ms` trailing silence (clipped off before a mid-sentence pause could occur).
3. **Leading/trailing silence:** Leading silence ranges from `480 ms` to `2730 ms`, which inflated `first_partial_ms` when measured from `t=0`.

---

## 2. Corrected Recording Inventory

A separate corrected dataset directory `tests/performance/recordings_v2/` and manifest workflow ([tests/performance/run_phase04_suite.py](file:///d:/Orviz/tests/performance/run_phase04_suite.py)) have been prepared while keeping `tests/performance/recordings/` intact:

- **Status:** `0` scenarios in `recordings_v2/` are marked `manually_verified: true` yet (waiting on human speaker to run `--repair` to re-record `02_technical_vocab` + `>= 120 s` `04_two_min_continuous` and enter/verify complete verbatim `.ref.txt` transcripts).

---

## 3. Audio Quality Measurements (Measured on Original WAVs)

All 8 recordings are 16 kHz, mono, 16-bit PCM (`clipping = 0.000%` across every file):

| Scenario | Duration | RMS | Peak | Clipping | Approx SNR | Leading Silence | Trailing Silence | Ref Words |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `01_indian_english` | 9.78 s | -23.7 dBFS | -0.4 dBFS | 0.000% | ~69.7 dB | 1140 ms | 3750 ms | 5 |
| `02_technical_vocab` | 6.21 s | -21.7 dBFS | -1.3 dBFS | 0.000% | ~74.6 dB | 540 ms | 1020 ms | 6 |
| `03_quiet_speech` | 8.01 s | -27.9 dBFS | -4.7 dBFS | 0.000% | ~67.4 dB | 1800 ms | 2490 ms | 3 |
| `04_two_min_continuous` | 42.42 s | -20.6 dBFS | -2.3 dBFS | 0.000% | ~75.6 dB | 2610 ms | 1170 ms | 49 |
| `05_mid_sentence_pauses` | 1.20 s | -19.0 dBFS | -4.2 dBFS | 0.000% | ~165.7 dB* | 480 ms | 0 ms | 3 |
| `06_background_noise` | 4.95 s | -26.0 dBFS | -5.8 dBFS | 0.000% | ~71.7 dB | 1830 ms | 480 ms | 2 |
| `07_repeated_corrections` | 13.92 s | -20.3 dBFS | -3.5 dBFS | 0.000% | ~76.3 dB | 2730 ms | 1050 ms | 6 |
| `08_fast_short_phrases` | 7.23 s | -22.7 dBFS | -1.6 dBFS | 0.000% | ~72.0 dB | 2070 ms | 2250 ms | 3 |

*\*`05_mid_sentence_pauses` had `0 ms` trailing silence and near-zero noise floor in the 10th-percentile frame.*

**Conclusion:** Microphone input gain, clipping, and SNR are healthy. Poor Moonshine accuracy on `04` cannot be blamed on clipping or low mic gain.

---

## 4. Corrected Small vs Tiny Comparison

**Pending verified `recordings_v2/` dataset.**  
[tests/performance/benchmark_asr.py](file:///d:/Orviz/tests/performance/benchmark_asr.py) has been updated to measure `first_partial_ms` from **both** audio start (`t=0`) and first speech onset (`first_partial_from_speech_ms`, `-40 dBFS` threshold). Once `recordings_v2/` is populated and verified via `--repair`, `--evaluate` will run both models twice on identical WAVs.

---

## 5. Alternative Local Engine Feasibility (Zero Recurring Cost)

| Engine | Architecture / Streaming Model | Genuine Streaming? | CPU / INT8 Support | Rust / Desktop Fit | Key Trade-off for ORVIX |
|---|---|---|---|---|---|
| **`sherpa-onnx`** (`zipformer-en-2023-06-26`) | ONNX Runtime transducer (`OnlineRecognizer`) | **Yes** (frame-by-frame) | Yes (`.int8.onnx`, `num_threads=1` avoids hybrid-core spin) | Native C/C++/Rust bindings | Larger `2023-06-26` Zipformer may fix the `20M` model's dropped opening words; outputs unpunctuated uppercase (needs local punctuation post-processing). |
| **`whisper.cpp`** (`base.en` / `small.en` `q5_0`/`q8_0`) | GGML C/C++ encoder-decoder | **No** (30 s context; `whisper-stream` is sliding-window chunking) | Yes (lean RAM, Q4/Q5/Q8) | Native C/C++/Rust (`whisper-rs`) | Strong Indian English & technical vocab accuracy, but rolling-window chunking causes interim churn or higher finalization latency. |
| **`faster-whisper`** (`base.en` / `small.en` `int8`) | CTranslate2 (Python/C++) | **No** (batch / VAD-segmented; LocalAgreement-2 is chunked) | Yes (INT8 oneDNN/MKL) | Heavier Python/C++ runtime | High accuracy, but not true frame-level streaming; better suited as a **final-pass / hybrid** second-pass refiner if needed. |

---

## 6. Recommended Next Experiments

1. Run `.\.venv\Scripts\python.exe tests\performance\run_phase04_suite.py --repair` to verify verbatim transcripts for `recordings_v2/` and re-record `02_technical_vocab` (all 8 terms) and `04_two_min_continuous` (`>= 120 s`).
2. Run `.\.venv\Scripts\python.exe tests\performance\run_phase04_suite.py --evaluate` to get trustworthy, dual-run `small-streaming` vs `tiny-streaming` metrics (including `first_partial_from_speech_ms`).
3. Benchmark `sherpa-onnx-streaming-zipformer-en-2023-06-26` (genuine streaming) and `whisper.cpp` / `faster-whisper` (`base.en` / `small.en` INT8, clearly labeled as chunked/batch) on the **same `recordings_v2/` WAVs** if Moonshine `small-streaming` still fails practical WER.

---

## 7. Explicit Phase 0 Approval Status

**HOLD — NOT APPROVED FOR PHASE 1.**  
Approved so far: **Strategy B microphone lifecycle** (`12.48 ms` mean activation-to-first-frame, `0.03%` normalized idle CPU, `61.6 ms` privacy disable).  
Blocked on: Verified `recordings_v2/` human-speech dataset and confirming an ASR engine (Moonshine `small-streaming` or `sherpa-onnx` / hybrid alternative) that meets practical Indian English + technical vocabulary accuracy on this laptop's CPU.
