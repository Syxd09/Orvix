# ORVIX — Phase 0.2 Benchmark Report

**Date:** December 3, 2026  
**Scope:** Real microphone hardware capture probe, measurement methodology upgrade, `sherpa-onnx` CPU investigation, and Moonshine Voice (`tiny-streaming`, `small-streaming`, `medium-streaming`) CPU comparison.

---

## 1. Hardware & Environment

| Component | Measured Value |
|---|---|
| **CPU** | 12th Gen Intel(R) Core(TM) i5-1235U (10 physical cores / 12 logical processors) |
| **Inference Mode** | CPU-only (no GPU acceleration) |
| **OS** | Windows |
| **Python** | 3.12.6 (local `.venv`) |
| **Audio Format** | 16 kHz, Mono, 16-bit PCM (`float32` normalized), 30 ms frames (480 samples) |
| **Default Mic Input** | `Microphone Array (Intel® Smart Sound Technology)` (44.1 kHz native) |
| **Moonshine Voice** | `moonshine-voice==0.1.6` |
| **sherpa-onnx** | `sherpa-onnx==2.0.3` (`sherpa-onnx-streaming-zipformer-en-20M-2023-02-17`) |

---

## 2. Measurement Methodology

All metrics are implemented in [tests/performance/benchmark_asr.py](file:///d:/Orviz/tests/performance/benchmark_asr.py):

- **Microphone stream open (`mic_open_ms`):** Wall-clock time to construct `sounddevice.InputStream(16000 Hz, 1 ch, 480 samples)`.
- **Microphone capture start (`mic_start_ms`):** Wall-clock time for `stream.start()` to return.
- **First audio frame delivery (`first_frame_ms`):** Time from `stream.start()` until the first 30 ms frame arrives in `audio_cb`.
- **First partial latency (`first_partial_ms`):** Time from stream start (or first audio frame in mic mode) until the first non-final `TranscriptEvent`.
- **Partial update cadence:** `min`, `mean`, `p95`, and `max` delta (ms) between consecutive non-final `TranscriptEvent`s.
- **Stable text latency (`stable_text_ms`):** Time from stream start until the normalized word sequence of an emitted event first matches the final transcript.
- **Finalization latency (`finalization_ms`):** Time from end-of-audio (`finish()` call) until the final transcript is returned.
- **Process CPU % (raw & normalized):** Exact OS process CPU time `(user + system)` delta via `psutil.Process.cpu_times()` divided by wall-clock duration (`cpu_raw_pct`), and divided by `12` logical processors (`cpu_norm_pct`).
- **System CPU %:** `psutil.cpu_percent(interval=None)` over the session window.
- **RAM (avg / peak RSS):** Mean and maximum `psutil.Process.memory_info().rss` sampled per 30 ms frame.
- **Quality diff (`QualityReport`):** Word-level `difflib.SequenceMatcher` against a known reference transcript (WER %, missing words, incorrect `ref -> hyp` pairs, extra/repeated words, punctuation count diff, and interim word revisions).

---

## 3. Real Microphone Hardware Probe

Measured directly on the laptop's `Microphone Array (Intel® Smart...)` via `sounddevice.InputStream` (16 kHz, mono, 30 ms blocks):

| Metric | Measured |
|---|---|
| `stream_open_ms` | **418.72 ms** |
| `stream_start_ms` | **0.61 ms** |
| `first_frame_ms` | **44.74 ms** |

**Engineering implication:** Opening the audio device on demand takes ~419 ms, which alone exceeds ORVIX's `< 200 ms` Right Alt activation target. ORVIX's Rust audio layer should keep the WASAPI input stream pre-opened (or use a lightweight ring-buffer gate) so activation latency is governed by `stream_start_ms` + `first_frame_ms` (~45 ms).

---

## 4. `sherpa-onnx` CPU Investigation (Task 4)

In Phase 0, `sherpa-onnx` reported `823.3%` avg / `1875.0%` peak CPU. Investigation on `sample_en.wav` (`5.55 s`, `realtime=True`) using exact `proc.cpu_times()` revealed:

| `sherpa-onnx` Config | Wall Time | Audio Duration | OS Process CPU Time | Raw CPU % | Normalized CPU % (12 cores) |
|---|---:|---:|---:|---:|---:|
| `num_threads=4` | 5.56 s | 5.55 s | 45.31 s | 814.5% | 67.9% |
| `num_threads=1` | 5.56 s | 5.55 s | **0.19 s** | **3.4%** | **0.3%** |

**Root causes:**
1. **Not faster-than-real-time:** `wall=5.56 s` matched `audio=5.55 s`.
2. **Unnormalized multi-core reporting + 30 ms sampling jitter:** `psutil.Process.cpu_percent()` sums across all 12 logical cores (up to 1200%), and calling `cpu_percent(interval=None)` every 30 ms hit Windows ~15.6 ms timer tick quantization, causing transient peaks >1200% (`1875%`).
3. **ONNX Runtime intra-op thread contention:** On Intel 12th Gen hybrid P/E cores, `num_threads=4` caused severe thread spin-waiting (`45.31 s` CPU time vs `0.19 s` with `num_threads=1` — a **238x** difference).

---

## 5. Model Comparison (Repeatable 16 kHz Speech WAVs)

### Test A — Standard English (`sample_en.wav`, 5.55 s)
Reference: `"I want to create a new project for my business using local streaming speech recognition."`

| Model | Load (cached) | First Partial | Partial Mean | Stable Text | Finalization | Wall/Audio | CPU (raw / norm) | Avg / Peak RAM | WER |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `moonshine` (`tiny-streaming`) | 0.45 s | **536.2 ms** | 541.4 ms | **4870.2 ms** | **7.2 ms** | 1.001x | 11.5% / 1.0% | 148.8 / 167.3 MB | **0.0%** |
| `moonshine` (`small-streaming`) | 0.53 s* | 578.3 ms | 547.1 ms | 5072.4 ms | 9.0 ms | 1.002x | 39.9% / 3.3% | 285.3 / 333.5 MB | **0.0%** |
| `moonshine` (`medium-streaming`) | 0.78 s* | 728.8 ms | 573.5 ms | 5316.9 ms | 314.2 ms | 1.057x | 81.0% / 6.7% | 435.3 / 488.3 MB | 0.0% (no `.`) |
| `sherpa-onnx` (`threads=1`) | 0.91 s | 1689.9 ms | 317.9 ms | 4869.2 ms | 10.8 ms | 1.002x | **3.4% / 0.3%** | **123.6 / 124.0 MB** | 46.7% |

*\*Cached load times measured on Test B; initial run included model download.*

### Test B — Technical Vocabulary (`sample_tech.wav`, 8.93 s)
Reference: `"Configure TypeScript, Electron, WASAPI audio capture, PostgreSQL, and Kubernetes without cloud APIs."`

| Model | First Partial | Finalization | Wall/Audio | CPU (raw / norm) | Avg / Peak RAM | WER | Key Errors |
|---|---:|---:|---:|---:|---:|---:|---|
| `moonshine` (`tiny-streaming`) | **535.8 ms** | **10.6 ms** | 1.002x | 17.1% / 1.4% | 150.9 / 176.5 MB | 58.3% | `wasapi -> ways app i`, `postgresql -> post-greSQL`, `kubernetes -> cover nets` |
| `moonshine` (`small-streaming`) | 561.4 ms | 11.3 ms | 1.002x | 38.4% / 3.2% | 279.4 / 331.4 MB | 41.7% | `wasapi -> waze app i`, `postgresql -> postgre sql` |
| `moonshine` (`medium-streaming`) | 610.6 ms | 750.1 ms | **1.111x** | 90.7% / 7.6% | 430.8 / 497.0 MB | **16.7%** | `wasapi -> weizapp i` |

---

## 6. Live Human-Speech Microphone Validation Status

The automated environment cannot physically speak into the laptop microphone. The 8 live human-speech scenarios (natural English, Indian English accent, technical vocabulary, short phrases, quiet speech, 2-minute continuous speech, mid-sentence pauses, and background noise) are **not yet recorded** and remain to be executed by a human speaker using:

```powershell
.\.venv\Scripts\python.exe tests\performance\benchmark_asr.py --mode mic --engine moonshine --moonshine-arch small-streaming --save-wav tests\performance\recordings\session.wav --reference "your spoken words"
```

Saved recordings can then be replayed identically across `tiny-streaming`, `small-streaming`, and `medium-streaming` with `--mode wav`.

---

## 7. Limitations & Decision

- **Moonshine `medium-streaming`** exceeds the `< 700 ms` first-partial target (`728.8 ms` on Test A), exceeds `< 500 ms` finalization (`750.1 ms` on Test B), and runs slower than real-time (`1.057x–1.111x`) on this CPU.
- **Moonshine `small-streaming`** meets all latency targets (`561–578 ms` first partial, `9–11 ms` finalization, `1.002x` real-time, `~3.2%` normalized CPU, `~332 MB` peak RAM) while improving technical vocabulary accuracy over `tiny-streaming`.
- **`sherpa-onnx`** is ultra-lightweight at `threads=1` (`0.3%` normalized CPU, `124 MB` RAM) but had `1689.9 ms` first-partial latency, missed opening words (`46.7%` WER), and outputs unpunctuated uppercase text.

### Decision: **Approve Moonshine Voice (tentatively `small-streaming`, with `tiny-streaming` as low-RAM fallback), pending human live-mic sign-off**

Proceed with Moonshine Voice as the primary engine behind `StreamingRecognizer`, and complete the 8 human-speech live-microphone recordings (especially Indian English accent, 2-minute continuous speech, and mid-sentence pauses) before locking the default model between `tiny-streaming` and `small-streaming`.
