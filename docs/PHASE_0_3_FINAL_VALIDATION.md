# ORVIX — Phase 0.3 Final Validation Report

**Date:** December 3, 2026  
**Phase 0 Status:** **HOLD — NOT APPROVED FOR PHASE 1**  
**Provisional Winner (Moonshine):** `small-streaming` over `tiny-streaming`, but **overall ASR accuracy on real laptop mic speech is not yet acceptable for Phase 1**.

---

## 1. Microphone Lifecycle Investigation (Approved)

Executed via [tests/performance/mic_lifecycle_experiment.py](file:///d:/Orviz/tests/performance/mic_lifecycle_experiment.py) on `Microphone Array (Intel® Smart Sound Technology)` (16 kHz, mono, 30 ms frames, 12 logical CPU cores).

| Metric | Strategy A (Open per activation) | Strategy B (Pre-initialized + software privacy gate) |
|---|---:|---:|
| Initial device open | 256.8 ms mean (every activation) | 221.5 ms open + 0.2 ms start (one-time) |
| Activation-to-first-frame | **302.2 ms** mean (p95: 374.7 ms, max: 392.5 ms) | **12.48 ms** mean (p95: 22.36 ms, max: 24.20 ms) |
| Idle CPU (gated, 4.0 s) | N/A (closed) | **0.39% raw / 0.03% normalized** (`0` frames processed) |
| Idle RSS RAM | N/A | **39.5 MB** |
| Concurrent Windows app access | Yes | **Yes** (shared mode allows 2nd `InputStream`) |
| Explicit privacy disable (`stop` + `close`) | 75.4–82.4 ms per stop | **61.6 ms** (closes OS audio handle completely) |

**Lifecycle Decision:** **Approve Strategy B** (pre-initialized shared-mode stream with zero-buffering software privacy gate + explicit Disable Microphone handle release).

### Microphone Recovery Status (Step 5)
- Physical USB mic unplug/reconnect, Bluetooth headset disconnect/reconnect, default Windows input device switching, and OS microphone permission revoke/restore were **not manually tested** in this session and remain **untested** (must be handled via stream error callbacks + re-initialization in Phase 2).

---

## 2. Human-Speech Recordings & Consistency (Step 2 & Step 3)

All 8 scenarios were recorded on the laptop microphone in `tests/performance/recordings/` and evaluated **twice** on identical WAV inputs via [tests/performance/run_phase03_suite.py](file:///d:/Orviz/tests/performance/run_phase03_suite.py) (`Run 1` saved in `phase03_run1.json`, `Run 2` in `phase03_summary.json`). Both runs produced **identical transcripts and WERs** with <2% timing variance.

### Small vs Tiny Streaming Comparison (Run 1 / Run 2)

| Scenario | Dur | `small-streaming` WER | `tiny-streaming` WER | `small` 1st Partial | `small` Final | `small` CPU (norm) | `small` Peak RAM | `tiny` CPU (norm) | `tiny` Peak RAM |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `01_indian_english` | 9.78 s | 100.0% | 100.0% | 1666.6–1669.2 ms | 5.3 ms | 1.2–1.3% | 278.2 MB | 0.6% | 154.9 MB |
| `02_technical_vocab` | 6.21 s | **33.3%** | 66.7% | 1115.1–1115.3 ms | 8.1–8.8 ms | 2.8–2.9% | 329.2 MB | 1.2–1.4% | 174.7 MB |
| `03_quiet_speech` | 8.01 s | 33.3% | 33.3% | 2180.1–2183.2 ms | 7.5–8.4 ms | 0.9–1.1% | 277.3 MB | 0.3% | 152.8 MB |
| `04_two_min_continuous` | 42.42 s | **85.7%** | 122.4% | 3286.8–3289.0 ms | 42.7–44.3 ms | 3.2–3.3% | 339.2 MB | 1.6% | 195.7 MB |
| `05_mid_sentence_pauses` | 1.20 s | 133.3% | **66.7%** | 1144.5–1145.7 ms | 111.7–117.4 ms | 2.2% | 274.8 MB | 0.9–1.0% | 159.0 MB |
| `06_background_noise` | 4.95 s | **0.0%** | **0.0%** | 2193.5–2194.4 ms | 68.4–74.3 ms | 1.1–1.2% | 280.2 MB | 0.4% | 169.0 MB |
| `07_repeated_corrections` | 13.92 s | **166.7%** | 266.7% | 3296.2–3296.7 ms | 14.7–15.5 ms | 2.3% | 318.3 MB | 1.1% | 188.4 MB |
| `08_fast_short_phrases` | 7.23 s | 33.3% | 33.3% | 2750.6–2752.3 ms | 4.7–5.4 ms | 0.9% | 293.2 MB | 0.4% | 174.6 MB |

> **Note on `first_partial_ms`:** Measured from WAV start (`t=0`), so leading silence in human recordings (0.5–2.5 s before speaking) adds to `first_partial_ms`. On zero-silence TTS audio in Phase 0.2, `small-streaming` achieved `561–578 ms` (`< 700 ms` target).

---

## 3. Error & Root-Cause Analysis (Step 4)

1. **Severe accuracy degradation on continuous Indian English (`04_two_min_continuous`, 42.42 s):**
   - `small-streaming` (85.7% WER, 25 substitutions, 16 insertions, 24 interim revisions) misheard:
     - `tests/performance/recordings/` → `"a few moments recording"`
     - `mic recovery` → `"might regarding"`
     - `small-streaming and tiny-streaming` → `"Squam streaming"`
     - `final model decision` → `"final water rejection"`
     - `updating the docs` → `"Combating the knots"`
   - `tiny-streaming` (122.4% WER, 27 subs, 6 dels, 27 ins) hallucinated `"my twitter"`, `"three million"`, `"scorns dreaming"`, `"Comparating the norms"`.
2. **Wake/command word confusion (`08_fast_short_phrases`):**
   - Both `small` and `tiny` transcribed `"type open now"` as `"Right? open Now,"` / `"right open Now,"`.
3. **Hallucinations in `tiny-streaming`:**
   - `02`: `"hi there"` → `"We have been hydrated."`
   - `07`: `"Bring those breaths. Right. Certainly, the windows, the things. Ramesi said... Microsoft's first call"`
4. **Recording / Reference-Text Caveats (kept transparent, not hidden):**
   - `02_technical_vocab.ref.txt` contained `"hi there is it working good"` (no technical acronyms were spoken in `02`, though technical terms *were* spoken in `04`).
   - `04_two_min_continuous.wav` was 42.42 s rather than 120 s.
   - `01_indian_english` and `07_repeated_corrections` contained spoken words/self-corrections not included in their terse `.ref.txt` files, which inflated insertion counts.

---

## 4. Final Decision & Next Steps

- **Model Comparison:** `moonshine-voice (small-streaming)` is clearly superior to `tiny-streaming` (fewer hallucinations, lower WER on continuous speech, still only `0.9–3.3%` normalized CPU and `275–339 MB` peak RAM).
- **Phase 0 Approval Status:** **HOLD — DO NOT START PHASE 1.**
  - While latency, CPU, RAM, and Strategy B microphone lifecycle all meet engineering targets, **real-microphone transcription accuracy on Indian English and technical terms (`85.7%` WER on `04` for `small-streaming`) does not yet meet practical dictation standards**.
- **Recommended Investigation Before Phase 1:**
  1. Check raw audio gain / SNR / PortAudio 44.1→16 kHz resampling quality on the recorded WAVs (`01`–`08`).
  2. Benchmark local CPU alternatives (e.g., `whisper.cpp` / `faster-whisper` `small.en` / `base.en` int8, or larger `sherpa-onnx` streaming models) on **these exact same 8 WAV files** for an apples-to-apples accuracy comparison.
