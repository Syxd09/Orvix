# ORVIX — Product Specification and Technical Architecture (v1.0)

**Version:** 1.0 · December 2026  
**Platform:** Windows Desktop  
**Target Hardware Baseline:** Windows laptop, 16 GB RAM, Intel integrated graphics (CPU inference)

---

## Fixed Core Decisions

1. **During speech:** Show live transcription in a floating pill. Do not automatically type changing interim words into the active application.
2. **Cost:** Strict ₹0 recurring cost. No paid APIs, subscriptions, usage-based services, or mandatory cloud infrastructure.
3. **Activation:** Support both **Right Alt** push-to-talk and **hands-free wake-word** activation.

**Central Engineering Decision:** ORVIX uses **local, streaming speech recognition** as its primary engine. Internet access may be available (e.g., for initial model/update downloads), but the core product must not depend on a paid cloud service or external server.

---

## 1. Product Definition

ORVIX is an independently developed Windows voice-typing and voice-control application that lets users operate their computer and dictate text using their voice.

### Primary Modes

- **Push-to-talk (Right Alt):** Hold Right Alt to start listening → speak naturally → see live words in the floating pill → release Right Alt to finish → insert finalized transcript into the previously focused application.
- **Hands-free (Wake phrase, initially `"Type"`):** Monitor for configurable wake phrase → say `"Type"` to activate dictation → speak without holding a key → see live transcript → silence/endpoint detector ends session → return to waiting mode.

### Core Product Principles

- **Live, not batch:** Speech recognition begins while the microphone is recording.
- **Local, not subscription-dependent:** Core features work without paid APIs or cloud accounts.
- **Fast, not artificially complicated:** Audio capture, recognition, and UI updates run concurrently.
- **Safe insertion:** Changing interim words remain in the preview; only finalized text is inserted.
- **Voice-first:** Typing, commands, and application control are central features.
- **User-controlled privacy:** Audio and transcripts stay on the device by default.

### Capability Roadmap

| Capability | Priority |
|---|---|
| Right Alt push-to-talk | P0 |
| Live transcription floating pill | P0 |
| Insert finalized text into active app | P0 |
| Hands-free wake phrase | P0 |
| Automatic punctuation and casing | P1 |
| Silence detection and auto-stop | P1 |
| Voice commands (`Send it`, `Enter`, etc.) | P1 |
| Open applications by voice | P1 |
| Personal dictionary | P1 |
| Transcription history | P2 |
| Custom wake phrase | P2 |
| Multiple languages | P2 |
| Custom vocabulary and shortcuts | P2 |
| Advanced AI rewriting (optional, local only) | Optional |

---

## 2. Technical Architecture

Hybrid desktop architecture:
- **Desktop Interface:** Electron + React + TypeScript + Tailwind CSS (floating pill, main window, settings, history, dictionary). Does not perform speech recognition itself.
- **Native Core:** Rust + Windows integration (WASAPI audio capture, state machine, wake-word detection, VAD, Windows text insertion, global keyboard hook, command routing).
- **Speech Recognition Engine:** Interchangeable `SpeechRecognizer` interface.
  - **Primary candidate (HOLD — Phase 0.3 validation inconclusive on Indian English / continuous mic speech):** Moonshine Voice (`small-streaming` preferred over `tiny-streaming`; local, streaming, CPU inference). Evaluating local CPU alternatives on the recorded Phase 0.3 WAVs before Phase 1.
  - **Alternative candidate:** `sherpa-onnx` (local, streaming, CPU inference, Windows support).
- **Storage:** Local SQLite for settings, personal dictionary, and transcription history.

### Audio Pipeline & Lifecycle Targets

- **Format:** PCM, Mono, 16 kHz (or engine-required sample rate)
- **Frame duration:** 20–40 ms (30 ms benchmarked)
- **Buffering:** Bounded, short rolling buffer
- **VAD:** Local voice activity detection
- **Microphone Lifecycle (measured in Phase 0.3):** Keep a shared-mode input stream pre-initialized with a zero-buffering software privacy gate during `Idle` (`12.48 ms` mean activation-to-first-frame vs `302.2 ms` for open-per-activation; `0.03%` normalized idle CPU), while providing an explicit **Disable Microphone** control that closes the OS audio handle (`~61.6 ms`).

### Performance Targets (CPU Inference)

| Measurement | Initial Target |
|---|---|
| Right Alt activation response | < 200 ms |
| First useful partial transcript | < 700 ms |
| Live transcript refresh | 200–400 ms |
| Finalization after release | < 500 ms |
| Idle CPU usage | As low as practical |

---

## 3. State Machine & Safeguards

States: `Idle` → `WakeListening` / `PushListening` → `Dictating` → `Finalizing` → `Inserting` → `Idle` / `WakeListening` (with `Error` recovery path).

Key safeguards:
- Only one dictation session active at a time.
- Releasing Right Alt must not accidentally trigger a second session.
- Wake-word detector must not activate during an existing dictation session.
- Microphone/engine failures must be surfaced clearly and recover cleanly without inserting incomplete text.
- Fixed allowlist for voice commands (never execute arbitrary shell/PowerShell commands).

---

## 4. Development Phases

- **Phase 0:** Research and technical proof (live audio capture + Moonshine Voice & `sherpa-onnx` streaming latency/CPU/RAM benchmark).
- **Phase 1:** Clean application foundation (Electron + React + TypeScript + Rust IPC).
- **Phase 2:** Audio foundation (WASAPI capture, buffering, VAD).
- **Phase 3:** Streaming transcription (interim vs stable vs final).
- **Phase 4:** Windows text insertion (focus tracking, Unicode, clipboard fallback).
- **Phase 5:** Right Alt activation (global press/release hook).
- **Phase 6:** Hands-free wake-word activation & silence endpointing.
- **Phase 7:** Text refinement (punctuation, capitalization, personal dictionary).
- **Phase 8:** Deterministic voice commands.
- **Phase 9:** Product interface (floating pill + dashboard).
- **Phase 10:** Reliability, privacy/license audit, and Windows installer.
