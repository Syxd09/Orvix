"""ORVIX Phase 0.4 — Read-only Dataset & Audio Quality Audit.

Inspects all .wav and .ref.txt files in tests/performance/recordings/ without
modifying or overwriting any original files.

Measures per recording:
  - Duration (s)
  - RMS level (dBFS)
  - Peak amplitude (linear and dBFS)
  - Clipping percentage (|sample| >= 0.999)
  - Approximate SNR (dB) from 90th vs 10th percentile 30 ms frame RMS
  - Leading silence (ms before first frame above speech threshold)
  - Trailing silence (ms after last frame above speech threshold)
  - Reference word count and words-per-second sanity flags
"""

from __future__ import annotations

import json
import re
import wave
from pathlib import Path

import numpy as np

RECORDINGS_DIR = Path(__file__).resolve().parent / "recordings"
FRAME_MS = 30
SPEECH_THRESH_DBFS = -40.0


def _dbfs(val: float) -> float:
    return float(20.0 * np.log10(max(val, 1e-9)))


def audit_wav(wav_path: Path, ref_path: Path) -> dict:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)

    dur_s = len(pcm) / sr
    rms = float(np.sqrt(np.mean(pcm**2))) if len(pcm) else 0.0
    peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
    clip_pct = float(np.mean(np.abs(pcm) >= 0.999) * 100.0) if len(pcm) else 0.0

    frame_len = int(sr * FRAME_MS / 1000)
    n_frames = len(pcm) // frame_len
    if n_frames > 0:
        frames = pcm[: n_frames * frame_len].reshape(n_frames, frame_len)
        frame_rms = np.sqrt(np.mean(frames**2, axis=1))
        frame_db = 20.0 * np.log10(np.maximum(frame_rms, 1e-9))
        p90 = float(np.percentile(frame_rms, 90))
        p10 = float(np.percentile(frame_rms, 10))
        snr_db = float(20.0 * np.log10(max(p90, 1e-9) / max(p10, 1e-9)))
        active_idx = np.where(frame_db > SPEECH_THRESH_DBFS)[0]
        if len(active_idx) > 0:
            leading_sil_ms = float(active_idx[0] * FRAME_MS)
            trailing_sil_ms = float((n_frames - 1 - active_idx[-1]) * FRAME_MS)
        else:
            leading_sil_ms = float(dur_s * 1000.0)
            trailing_sil_ms = 0.0
    else:
        snr_db = 0.0
        leading_sil_ms = 0.0
        trailing_sil_ms = 0.0

    ref_text = ref_path.read_text(encoding="utf-8").strip() if ref_path.exists() else ""
    ref_words = re.findall(r"[a-z0-9']+", ref_text.lower())
    active_s = max(dur_s - (leading_sil_ms + trailing_sil_ms) / 1000.0, 0.1)
    wps = len(ref_words) / active_s

    return {
        "scenario": wav_path.stem,
        "sample_rate": sr,
        "channels": ch,
        "sample_width_bytes": sw,
        "duration_s": round(dur_s, 2),
        "rms_dbfs": round(_dbfs(rms), 1),
        "peak_linear": round(peak, 4),
        "peak_dbfs": round(_dbfs(peak), 1),
        "clipping_pct": round(clip_pct, 4),
        "approx_snr_db": round(snr_db, 1),
        "leading_silence_ms": round(leading_sil_ms, 0),
        "trailing_silence_ms": round(trailing_sil_ms, 0),
        "ref_word_count": len(ref_words),
        "ref_words_per_active_sec": round(wps, 2),
        "ref_text": ref_text,
    }


def main() -> None:
    results = []
    for wav_path in sorted(RECORDINGS_DIR.glob("*.wav")):
        ref_path = wav_path.with_suffix(".ref.txt")
        row = audit_wav(wav_path, ref_path)
        results.append(row)
        print(
            f"{row['scenario']:24s} | dur={row['duration_s']:5.2f}s | "
            f"rms={row['rms_dbfs']:5.1f}dBFS | peak={row['peak_dbfs']:5.1f}dBFS | "
            f"clip={row['clipping_pct']:5.3f}% | snr~{row['approx_snr_db']:4.1f}dB | "
            f"lead={row['leading_silence_ms']:5.0f}ms | trail={row['trailing_silence_ms']:5.0f}ms | "
            f"words={row['ref_word_count']:2d} ({row['ref_words_per_active_sec']:.2f}/s)"
        )

    out_path = Path(__file__).resolve().parent / "results" / "phase04_audio_audit.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved audit -> {out_path}")


if __name__ == "__main__":
    main()
