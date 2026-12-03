# ORVIX

Local, zero-recurring-cost Windows voice-typing and voice-control application with live floating-pill transcription, Right Alt push-to-talk, and hands-free wake-word activation.

## Current Milestone: Phase 0 — Streaming ASR Benchmark

Before building the Electron + Rust desktop application, Phase 0 benchmarks local streaming speech recognition engines (**Moonshine Voice** and **sherpa-onnx**) on target hardware (CPU inference).

See [docs/PRODUCT_SPEC.md](docs/PRODUCT_SPEC.md) for the full v1.0 specification and roadmap.

## Quick Start (Phase 0 Benchmark)

```powershell
# Activate the local virtual environment
.\.venv\Scripts\Activate.ps1

# Run engine verification & synthetic streaming latency/CPU/RAM benchmark
python tests/performance/benchmark_asr.py --mode synthetic

# Run live microphone streaming test (Moonshine or sherpa-onnx)
python tests/performance/benchmark_asr.py --mode mic --engine moonshine
python tests/performance/benchmark_asr.py --mode mic --engine sherpa
```
