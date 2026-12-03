# ORVIX — Phase 0.5.1 Validation Report

**Date:** December 3, 2026  
**Phase 1 Decision:** **HOLD**

---

## Section 1: Executive Summary

The **Moonshine Small Streaming + `whisper.cpp` (`base.en-q5_1`) Hybrid Architecture** is functionally viable offline at ₹0 recurring cost on the target `Intel i5-1235U` CPU, delivering `364–796 ms` live first-partial text in the pill and substantially cleaner final transcripts than Moonshine alone on continuous Indian English (`04`), quiet speech (`03`), and `"microphone"` (`07`).

However, **Phase 1 is on HOLD** for two evidence-backed reasons:
1. **Dataset completeness:** In `tests/performance/recordings_v2/`, only `01_indian_english` (`8` keywords on a `20.10 s` clip) is marked `manually_verified: true`; `02`–`07` have empty `.ref.txt` files, `04_two_min_continuous.wav` is `31.41 s` (`< 120 s`), and `08` is unverified.
2. **Final-pass latency target gap:** `whisper.cpp base.en-q5_1` requires `2.96–3.99 s` on short/normal utterances (`< 10 s`), exceeding the `< 1.0 s` short-phrase and `< 1.5 s` ordinary-sentence targets unless short utterances route directly through Moonshine (`4.7–9.1 ms` finalization) or the user accepts a ~3 s finalization pause on longer sentences.

---

## Section 2: Dataset Status (`tests/performance/recordings_v2/`)

Validated via [tests/performance/validate_phase051_dataset.py](file:///d:/Orviz/tests/performance/validate_phase051_dataset.py) (raw data in [phase051_dataset_validation.json](file:///d:/Orviz/tests/performance/results/phase051_dataset_validation.json)):

| Scenario | Duration | Format | Clipping | Ref Words | Manually Verified | Repair Status |
|---|---:|---|---:|---:|---|---|
| `01_indian_english` | 20.10 s | 16 kHz, Mono | 0.0% | 8 | **Yes** | `verified` (note: 8 keywords only for 20.1 s clip) |
| `02_technical_vocab` | 5.01 s | 16 kHz, Mono | 0.0% | 0 | No | `needs_reference` |
| `03_quiet_speech` | 7.62 s | 16 kHz, Mono | 0.0% | 0 | No | `needs_reference` |
| `04_two_min_continuous` | 31.41 s | 16 kHz, Mono | 0.0% | 0 | No | `needs_rerecord` (`< 120 s` & empty ref) |
| `05_mid_sentence_pauses` | 5.25 s | 16 kHz, Mono | 0.0% | 0 | No | `needs_reference` |
| `06_background_noise` | 4.38 s | 16 kHz, Mono | 0.0% | 0 | No | `needs_reference` |
| `07_repeated_corrections` | 9.24 s | 16 kHz, Mono | 0.0% | 0 | No | `needs_reference` |
| `08_fast_short_phrases` | 7.23 s | 16 kHz, Mono | 0.0% | 3 | No | `needs_manual_verification` |

---

## Section 3: `whisper.cpp` Model Comparison (Batch, CPU, `n_threads=4`)

Measured via [tests/performance/compare_whisper_models.py](file:///d:/Orviz/tests/performance/compare_whisper_models.py) (`1` warm-up + `2` measured passes, raw JSON in [phase051_whisper_comparison.json](file:///d:/Orviz/tests/performance/results/phase051_whisper_comparison.json)):

| Model | File & Size | Load Time | Short/Normal Proc Time (`4–9 s` clips) | `31.4 s` Clip Proc Time | RTF Range | CPU (norm) | Peak RSS | Quality Summary |
|---|---|---:|---:|---:|---:|---:|---:|---|
| **`base.en-q5_1`** | `ggml-base.en-q5_1.bin` (`57.0 MB`) | 0.31 s | 2.99–3.99 s | 7.10–7.75 s | 0.177x–0.773x | 31.4–32.9% | 250.5 MB | Cleaner continuous English (`04`), got `"microphone"` (`07`) and `"Hello, hello, hello."` (`03`); spelled out `W-A-S-A-P-I` (`01`). |
| **`tiny.en-q5_1`** | `ggml-tiny.en-q5_1.bin` (`30.7 MB`) | 3.60 s* | **1.28–1.86 s** | **3.20–3.26 s** | **0.102x–0.355x** | 31.2–33.2% | **205.9 MB** | Faster, spelled `WASAPI`/`OAuth`/`JSON` cleanly (`01`), but degraded on `04` (`"call, feeling and grinding, saving"`) and `07` (`"micro-home"`). |

*\*Initial load included one-time model initialization after download.*

---

## Section 4: VAD Findings

Measured via [tests/performance/investigate_vad_and_hybrid.py](file:///d:/Orviz/tests/performance/investigate_vad_and_hybrid.py) ([phase051_vad_and_hybrid.json](file:///d:/Orviz/tests/performance/results/phase051_vad_and_hybrid.json)):

1. **Short/normal clips (`< 30 s`):** Whisper pads its encoder to a fixed `30 s` context window (`n_audio_ctx = 1500`), so trimming `5.01 s -> 3.27 s` (`02`) or `7.62 s -> 3.81 s` (`03`) did **not** speed up `base.en` (`2958 ms -> 3031 ms`; `3077 ms -> 3084 ms`), and caused `tiny.en` to clip `"Hi there"` → `"either"` on `02`.
2. **Splicing across mid-utterance pauses (`01_indian_english`, 5 spans concatenated `20.10 s -> 13.14 s`):** Caused `base.en` to **regress from `3488 ms` to `13521 ms`** and emit trailing hallucinated tokens (`J-S-O-P-I, and,`). **Never splice mid-utterance pauses into one Whisper call.**
3. **Boundary crossing (`04_two_min_continuous`, `31.41 s -> 28.14 s`):** Trimming leading/trailing silence dropped the clip below Whisper's `30 s` window boundary, cutting `base.en` latency from **`7018 ms` to `3905 ms`** (**44% faster**) without hurting transcript quality.
4. **Short-utterance direct handling:** Moonshine Small Streaming finalized `02` (`"Hi there, is it working good?"`) in **`7.2 ms`** — identical text to `base.en` (`2958 ms`).

---

## Section 5: Hybrid Pipeline Results (`Moonshine Small Streaming` Live + `whisper.cpp base.en` Final)

| Bucket | Scenario | Moonshine Live Output | Whisper `base.en` Full Output | Similarity |
|---|---|---|---|---:|
| Short (`<6 s`) | `02_technical_vocab` (`5.01 s`) | `'Hi there, is it working good?'` | `'Hi there, is it working good?'` | 1.000 |
| Short (`<6 s`) | `05_mid_sentence_pauses` (`5.25 s`) | `"Arthur Massine. I'd found a scene."` | `'Heart of machine. Heart of machine.'` | 0.167 |
| Short (`<6 s`) | `06_background_noise` (`4.38 s`) | `'Hello. Hello,'` | `'Hello. Hello.'` | 1.000 |
| Normal (`6–15 s`) | `03_quiet_speech` (`7.62 s`) | `'Hello. Hanno, Hanno,'` | `'Hello, hello, hello.'` | 0.333 |
| Normal (`6–15 s`) | `07_repeated_corrections` (`9.24 s`) | `'Windows settings, privacy, security, Michael Holm, Holm.'` | `'Windows settings, privacy security, microphone, call.'` | 0.615 |
| Normal (`6–15 s`) | `08_fast_short_phrases` (`7.23 s`) | `'Right? open Now,'` | `'Open now.'` | 0.800 |
| Long (`>15 s`) | `01_indian_english` (`20.10 s`) | `'TypeScript, Electron, W a s a p i... Posterous fuel, Api Json J. S. O.'` | `'TypeScript Electron, W-A-S-A-P-I, co-op cumulative, postress Q-L-A-P-I JSON.'` | 0.429 |
| Long (`>15 s`) | `04_two_min_continuous` (`31.41 s`) | `"...Salt, peanut and pineapple shrimp..."` | `'Once your recordings are saved in this performance recording... small streaming and tiny streaming...'` | 0.562 |

---

## Section 6: Performance (Reported Separately by Latency Stage & Utterance Bucket)

- **Mic Open / First Frame (Phase 0.3 Strategy B):** `221.5 ms` one-time startup open, **`12.48 ms`** mean activation-to-first-frame, `0.03%` normalized idle CPU.
- **Live Streaming (`Moonshine Small Streaming`, 30 ms frames):**
  - First partial from speech onset: **364.2–796.1 ms** (`364–507 ms` on 6/8 clips; `697 ms` on `08`, `796 ms` on `06`).
  - Moonshine-only finalization: **4.7–172.3 ms** (`4.7–9.1 ms` on short/normal clips).
  - Normalized CPU: **1.2–6.0%** | Peak RSS: **272–372 MB** | RTF: **1.001–1.006x**.
- **Final-Pass `whisper.cpp base.en-q5_1` (End-to-End Delay After Speech Ends):**
  - Short (`< 6 s`): **2958–3440 ms** (exceeds `< 1000 ms` target)
  - Normal (`6–15 s`): **3038–3103 ms** (exceeds `< 1500 ms` target)
  - Long (`> 15 s`): **3488 ms** (`20.1 s` clip), **3905 ms** VAD-trimmed / **7018 ms** full (`31.4 s` clip)

---

## Section 7: Accuracy (Verified References Only)

Only `01_indian_english` (`20.10 s`) has `manually_verified: true` in `manifest.json`; `02`–`08` are excluded from WER:

- **`01_indian_english`** (ref: `TypeScript, Electron, WASAPI, OAuth, Kubernetes, PostgreSQL, API, JSON` — 8 keywords only, while audio is `20.10 s`):
  - `whisper.cpp base.en-q5_1`: **WER 187.5%** (spelling out `W-A-S-A-P-I`, `Q-L-A-P-I`, plus extra spoken words not in ref).
  - `whisper.cpp tiny.en-q5_1`: **WER 87.5%** (recognized `TypeScript`, `Electron`, `WASAPI`, `OAuth`, `API`, `JSON`, plus extra spoken words).

---

## Section 8: Known Problems

1. **Unverified `.ref.txt` files (`02`–`08`) and short `04` (`31.41 s < 120 s`):** Prevents formal multi-scenario WER sign-off.
2. **Short-phrase final-pass latency (`~3.0 s` on `base.en`):** Too slow for quick voice commands (`"Open now"`, `"Send it"`) if every short utterance waits for Whisper.
3. **Acronym formatting:** `base.en` spells out `W-A-S-A-P-I` and mishears `PostgreSQL` (`postress Q-L`); requires ORVIX's P1 Personal Dictionary / deterministic post-processing.

---

## Section 9: Recommended Architecture

**Recommended Architecture:** **Moonshine Small Streaming + `whisper.cpp` (`base.en-q5_1`) Hybrid with Short-Utterance / Command Fast-Path**
- **Live floating pill:** Moonshine Small Streaming (`364–507 ms` first partial, `1–6%` CPU).
- **Short commands / `< 2 s` active speech:** Use Moonshine directly (`< 10 ms` finalization) so voice commands feel instant.
- **Longer dictation (`>= 2 s` active speech):** Run `whisper.cpp base.en-q5_1` with **leading/trailing silence trimming only** (no mid-utterance splicing) for superior continuous English accuracy at ₹0 cost.

---

## Section 10: Phase 1 Decision

**HOLD**

Phase 1 (Electron + Rust application scaffolding) must wait until:
1. `tests/performance/recordings_v2/` has complete, manually verified `.ref.txt` transcripts for `01`–`08` and a `>= 120 s` recording for `04_two_min_continuous`.
2. You confirm acceptance of the `~3.0 s` `whisper.cpp base.en-q5_1` finalization delay on multi-sentence dictation (paired with `< 10 ms` Moonshine fast-path for short commands).
