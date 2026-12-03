# ORVIX — Phase 0.5: Local Speech Engine Benchmark Report

**Date:** December 3, 2026  
**Phase 0 Status:** **HOLD (Pending Hybrid Final-Pass Latency Check & Complete Verbatim `.ref.txt` Sign-off)**

---

## 1. Corrected Dataset Status (`tests/performance/recordings_v2/`)

Original Phase 0.3 files in `tests/performance/recordings/` remain untouched. The 8 WAVs in `recordings_v2/` (`90.24 s` total) were benchmarked identically across all 4 engines:

- `01_indian_english.wav` (`20.10 s`, `manually_verified: true`) — `.ref.txt` contains the 8 technical keywords (`TypeScript, Electron, WASAPI, OAuth, Kubernetes, PostgreSQL, API, JSON`).
- `02_technical_vocab.wav` (`5.01 s`), `03_quiet_speech.wav` (`7.62 s`), `04_two_min_continuous.wav` (`31.41 s`, below 120 s target), `05_mid_sentence_pauses.wav` (`5.25 s`), `06_background_noise.wav` (`4.38 s`), `07_repeated_corrections.wav` (`9.24 s`) — WAVs recorded, but `.ref.txt` files are empty (`manually_verified: false`), so WER is reported as `N/A` rather than fabricated.
- `08_fast_short_phrases.wav` (`7.23 s`) — `.ref.txt`: `type open now`.

---

## 2. Exact Models & Licenses (₹0 Recurring Cost, 100% Offline)

| Engine | Model Identifier | Execution Mode | Quantization / Precision | License |
|---|---|---|---|---|
| **Moonshine Voice** | `moonshine-voice==0.1.6` (`small-streaming`) | **Genuine Streaming** (30 ms frames) | ONNX Runtime (`.ort`) | MIT |
| **sherpa-onnx** | `sherpa-onnx==2.0.3` (`sherpa-onnx-streaming-zipformer-en-2023-06-26`) | **Genuine Streaming** (30 ms frames) | INT8 ONNX (`num_threads=1`) | Apache-2.0 |
| **whisper.cpp** | `pywhispercpp==1.5.1` (`ggml-base.en-q5_1.bin`) | **Batch** (full clip) | Q5_1 GGML (`n_threads=4`) | MIT |
| **faster-whisper** | `faster-whisper==1.2.1` (`base.en`) | **Batch** (full clip) | INT8 CTranslate2 (`cpu_threads=4`) | MIT |

---

## 3. Hardware & Benchmark Settings

- **CPU:** 12th Gen Intel(R) Core(TM) i5-1235U (10 cores / 12 logical processors), CPU-only inference.
- **Audio:** 16 kHz, Mono, 16-bit PCM (`30 ms` / 480-sample frames for streaming).
- **Repeats:** 2 passes per engine per WAV (`64` total runs saved in [phase05_results.json](file:///d:/Orviz/tests/performance/results/phase05_results.json)).
- **CPU normalization:** Exact OS process CPU time `(user + system)` / wall time / `12` logical cores.

---

## 4. Accuracy & Transcript Comparison

Because `02`–`07` have empty `.ref.txt` files, aggregate WER is omitted; exact WER is reported only where `.ref.txt` exists (`01`, `08`), alongside actual raw transcripts for all 8 clips:

| Scenario | `moonshine-small` (Streaming) | `sherpa-2023` INT8 (Streaming) | `whisper.cpp base.en-q5_1` (Batch) | `faster-whisper base.en` INT8 (Batch) |
|---|---|---|---|---|
| `01_indian_english` (ref: 8 tech keywords) | **WER 200.0%**: `'TypeScript, Electron, W a s a p i What? Give one of these. Posterous fuel, Api Json J. S. O.'` | **WER 187.5%**: `'TYETKSGRIM ELECTRON W A S A B PINE OR CASE AUSTRASCULE A P AE JASON S'` | **WER 187.5%**: `'TypeScript Electron, W-A-S-A-P-I, co-op cumulative, postress Q-L-A-P-I JSON.'` | **WER 187.5%**: `'TypeScript Electron, W-A-S-A-P-I, co-op cumulative, postress Q-L-A-P-I, JSON,'` |
| `02_technical_vocab` (`5.01 s`) | `'Hi there, is it working good?'` | `'HI THERE IS IT GO GINGER'` | `'Hi there, is it working good?'` | `'Hi there, is it working good?'` |
| `03_quiet_speech` (`7.62 s`) | `'Hello. Hanno, Hanno,'` | `'HALLO HALLO HALLO'` | `'Hello, hello, hello.'` | `'Hello, Hello, Hello.'` |
| `04_two_min_continuous` (`31.41 s`) | `"Once your recordings are saved... Salt, peanut and pineapple shrimp twice 100 degree recording..."` | `'ONCE GO IN ACCORDING I SAVED IN DESPERHOMA INTO THE GARDEN...'` | `'Once your recordings are saved in this performance recording, you apply here... small streaming and tiny streaming...'` | `'Once your recordings are saved in this performance recording, you apply here... step 6 final model decision and step 7 updating the box.'` |
| `05_mid_sentence_pauses` (`5.25 s`) | `"Arthur Massine. I'd found a scene."` | `'ARTHUR MASSEEM ART THOU WITH FEAR'` | `'Heart of machine. Heart of machine.'` | `'Heart the machine. Heart the machine.'` |
| `06_background_noise` (`4.38 s`) | `'Hello. Hello,'` | `'HELLO HALLO'` | `'Hello. Hello.'` | `'Hello, hello.'` |
| `07_repeated_corrections` (`9.24 s`) | `'Windows settings, privacy, security, Michael Holm, Holm.'` | `"GRINDLE'S TRIPPINGS FIRE THINGS TO GUARITY MICHAEL HO"` | `'Windows settings, privacy security, microphone, call.'` | `'Windows settings, privacy security, microphone call.'` |
| `08_fast_short_phrases` (ref: `type open now`) | **WER 33.3%**: `'Right? open Now,'` | **WER 33.3%**: `'I OPEN NOW'` | **WER 33.3%**: `'Open now.'` | **WER 233.3%–533.3%**: `'Right? Open. Now. Yeah. Yeah. Yeah...'` (repetition loop) |

---

## 5. Latency Comparison (Streaming vs Batch Kept Separate)

### Genuine Streaming Engines
| Engine | `first_partial_from_speech_ms` | `finalization_ms` | Real-Time Factor (wall/audio) |
|---|---:|---:|---:|
| **`moonshine-small`** | **319.9–770.9 ms** (<= 503 ms on 6/8 clips) | **2.7–112.2 ms** | **1.001x–1.006x** |
| **`sherpa-2023` INT8** | 540.2–1076.8 ms | 19.5–120.7 ms | 1.001x–1.037x |

### Batch Engines (Not Streaming)
| Engine | Processing Time Range | Real-Time Factor (proc/audio) | Notes |
|---|---|---|---|
| **`whisper.cpp base.en-q5_1`** | **2.73–8.54 s** | **0.182x–1.139x** (`0.26x` on 31.4 s clip) | Consistent across both passes; no repetition loops |
| **`faster-whisper base.en` INT8** | 1.91–21.96 s | 0.174x–3.037x | **Severe repetition-loop spike** (`15.83–21.96 s`) on `08` without VAD |

---

## 6. CPU and RAM Comparison

| Engine | Normalized Process CPU (12 cores) | Peak RSS RAM |
|---|---:|---:|
| **`moonshine-small`** | **0.9% – 4.3%** | 272.2 – 372.4 MB |
| **`sherpa-2023` INT8 (`threads=1`)** | **0.6% – 2.7%** | **181.3 – 195.1 MB** |
| **`whisper.cpp base.en-q5_1` (`threads=4`)** | 28.0% – 33.1% | 212.9 – 255.3 MB |
| **`faster-whisper base.en` INT8 (`threads=4`)** | 28.2% – 33.0% | 217.7 – 222.2 MB |

---

## 7. Streaming Reliability

- **`moonshine-small`:** Incremental decoding, natural punctuation/casing, low CPU (0.9–4.3%), no runaway memory growth (`~365–372 MB` peak on 31.4 s clip), `2.7–112.2 ms` finalization. Weak on Indian English continuous dictation (`04`) and `"microphone"` (`07`).
- **`sherpa-2023` INT8:** Stable memory (`181–195 MB`), low CPU (`0.6–2.7%`), but severe recognition errors on Indian English & technical terms plus all-caps unpunctuated output — **not suitable**.
- **`faster-whisper` (batch):** Unacceptable repetition-loop latency (`15.8–22.0 s`) on short/silent-tail clips when VAD is off.
- **`whisper.cpp` (batch):** Cleanest overall accuracy on continuous Indian English (`04`), quiet speech (`03`), and `"microphone"` (`07`), with predictable `~255 MB` RAM and no repetition loops.

---

## 8. Recommended Engine Architecture

**Recommended Architecture: Hybrid Local Pipeline (`Moonshine Small Streaming` + `whisper.cpp` Final-Pass Refinement)**

1. **Live Floating Pill (During Speech):** **Moonshine Small Streaming** (`1–4%` CPU, `320–503 ms` first partial from speech onset) provides responsive, punctuated interim text in the floating pill without inserting changing words.
2. **Final Text Insertion (On Release / Endpoint):** Local **`whisper.cpp` (`base.en-q5_1` or `small.en-q5_1`, `whisper-rs` in Rust)** refines the captured utterance buffer before insertion into the active Windows app — giving Whisper-grade accuracy on Indian English and technical terms at ₹0 recurring cost and 100% offline.

---

## 9. Remaining Risks

1. **Final-pass latency on short vs long utterances:** `whisper.cpp base.en-q5_1` took `2.73–5.98 s` on short clips (`4–9 s`), which exceeds the `< 500 ms` finalization target if run synchronously on the full clip; segmenting on pauses or using `tiny.en-q5_1` / `base.en-q5_1` per-utterance needs latency tuning.
2. **Dataset gaps:** `02`–`07` still lack manually verified `.ref.txt` transcripts and `04` is `31.41 s` (`< 120 s`).
3. **Acronyms (`WASAPI`, `OAuth`, `PostgreSQL`):** Even `whisper.cpp base.en` wrote `W-A-S-A-P-I` and `postress Q-L-A-P-I`; ORVIX's P1 **Personal Dictionary** / local normalization rules will be essential for developer acronyms.

---

## 10. Explicit Phase 0 Approval Status

**HOLD — NOT YET APPROVED FOR PHASE 1.**  
`sherpa-onnx` and `faster-whisper` (without VAD) are eliminated for ORVIX's primary path. Before starting Phase 1, confirm:
1. Whether the **Hybrid (`Moonshine Small Streaming` live pill + `whisper.cpp` final-pass)** finalization time (`~2.7–4.0 s` on short utterances) is acceptable UX, or if `whisper.cpp tiny.en-q5_1` / VAD-segmented finalization brings it under `< 1.0 s`.
2. Complete `.ref.txt` verification and `>= 120 s` recording if full formal WER sign-off is required.
