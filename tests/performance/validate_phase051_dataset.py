"""ORVIX Phase 0.5.1 — Task A: Dataset Validation & Manifest Repair.

Inspects tests/performance/recordings_v2/ without modifying any WAV files or
fabricating reference transcripts. Updates manifest.json with audio metadata
and explicit verification/repair status for every recording.
"""

from __future__ import annotations

import json
import re
import wave
from pathlib import Path

import numpy as np

V2_DIR = Path(__file__).resolve().parent / "recordings_v2"
MANIFEST_PATH = V2_DIR / "manifest.json"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

TECH_TERMS = [
    "typescript", "electron", "wasapi", "oauth", "kubernetes", "postgresql", "api", "json"
]

EXPECTED_SCENARIOS = [
    "01_indian_english",
    "02_technical_vocab",
    "03_quiet_speech",
    "04_two_min_continuous",
    "05_mid_sentence_pauses",
    "06_background_noise",
    "07_repeated_corrections",
    "08_fast_short_phrases",
]


def inspect_wav(wav_path: Path) -> dict:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)

    dur_s = len(pcm) / sr
    rms = float(np.sqrt(np.mean(pcm**2))) if len(pcm) else 0.0
    peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
    clip_pct = float(np.mean(np.abs(pcm) >= 0.999) * 100.0) if len(pcm) else 0.0

    frame_len = int(sr * 30 / 1000)
    nf = len(pcm) // frame_len
    leading_ms = 0.0
    trailing_ms = 0.0
    if nf > 0:
        frames = pcm[: nf * frame_len].reshape(nf, frame_len)
        fdb = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(frames**2, axis=1)), 1e-9))
        active = np.where(fdb > -40.0)[0]
        if len(active) > 0:
            leading_ms = float(active[0] * 30)
            trailing_ms = float((nf - 1 - active[-1]) * 30)
        else:
            leading_ms = float(dur_s * 1000.0)

    return {
        "sample_rate": sr,
        "channels": ch,
        "sample_width_bytes": sw,
        "duration_seconds": round(dur_s, 2),
        "rms_dbfs": round(float(20.0 * np.log10(max(rms, 1e-9))), 1),
        "peak_dbfs": round(float(20.0 * np.log10(max(peak, 1e-9))), 1),
        "clipping_pct": round(clip_pct, 4),
        "leading_silence_ms": round(leading_ms, 0),
        "trailing_silence_ms": round(trailing_ms, 0),
    }


def main() -> None:
    existing_manifest: dict = (
        json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if MANIFEST_PATH.exists()
        else {}
    )
    updated_manifest: dict[str, dict] = {}
    summary_rows: list[dict] = []

    for sid in EXPECTED_SCENARIOS:
        wav_path = V2_DIR / f"{sid}.wav"
        ref_path = V2_DIR / f"{sid}.ref.txt"
        prev = existing_manifest.get(sid, {})

        wav_exists = wav_path.exists()
        ref_exists = ref_path.exists()
        ref_text = ref_path.read_text(encoding="utf-8").strip() if ref_exists else ""
        ref_non_empty = len(ref_text) > 0
        manually_verified = bool(prev.get("manually_verified", False)) and ref_non_empty

        audio_info = inspect_wav(wav_path) if wav_exists else {
            "sample_rate": None, "channels": None, "sample_width_bytes": None,
            "duration_seconds": 0.0, "rms_dbfs": None, "peak_dbfs": None,
            "clipping_pct": None, "leading_silence_ms": None, "trailing_silence_ms": None,
        }

        notes: list[str] = []
        repair_status = "verified"

        if not wav_exists:
            repair_status = "missing_wav"
            notes.append("WAV file missing")
        elif not ref_non_empty:
            repair_status = "needs_reference"
            notes.append("Reference transcript is empty")
        elif not manually_verified:
            repair_status = "needs_manual_verification"
            notes.append("Reference transcript not marked manually_verified")

        if wav_exists and sid == "04_two_min_continuous" and audio_info["duration_seconds"] < 120.0:
            repair_status = "needs_rerecord"
            notes.append(f"Duration {audio_info['duration_seconds']}s < 120s minimum")

        if ref_non_empty and sid == "02_technical_vocab":
            lower_ref = ref_text.lower()
            missing_terms = [t for t in TECH_TERMS if t not in lower_ref]
            if missing_terms:
                notes.append(f"Missing tech terms in ref: {missing_terms}")

        if sid == "01_indian_english" and ref_non_empty:
            words = re.findall(r"[a-z0-9']+", ref_text.lower())
            if audio_info["duration_seconds"] > 15.0 and len(words) <= 10:
                notes.append("Ref has only 8 keywords for 20.1s clip; verify full audible speech")

        entry = {
            "filename": wav_path.name,
            "duration_seconds": audio_info["duration_seconds"],
            "sample_rate": audio_info["sample_rate"],
            "channels": audio_info["channels"],
            "rms_dbfs": audio_info["rms_dbfs"],
            "peak_dbfs": audio_info["peak_dbfs"],
            "clipping_pct": audio_info["clipping_pct"],
            "leading_silence_ms": audio_info["leading_silence_ms"],
            "trailing_silence_ms": audio_info["trailing_silence_ms"],
            "transcript_file": ref_path.name if ref_exists else None,
            "ref_word_count": len(re.findall(r"[a-z0-9']+", ref_text.lower())),
            "manually_verified": manually_verified,
            "recording_notes": "; ".join(notes) if notes else "OK",
            "repair_status": repair_status,
        }
        updated_manifest[sid] = entry
        summary_rows.append({"scenario": sid, **entry})
        print(
            f"{sid:24s} | dur={entry['duration_seconds']:6.2f}s | "
            f"sr={entry['sample_rate']} ch={entry['channels']} | "
            f"clip={entry['clipping_pct']}% | ref_words={entry['ref_word_count']:2d} | "
            f"verified={str(manually_verified):5s} | status={repair_status} | {entry['recording_notes']}"
        )

    MANIFEST_PATH.write_text(json.dumps(updated_manifest, indent=2), encoding="utf-8")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "phase051_dataset_validation.json").write_text(
        json.dumps(summary_rows, indent=2), encoding="utf-8"
    )
    print(f"\nUpdated {MANIFEST_PATH} and saved phase051_dataset_validation.json")


if __name__ == "__main__":
    main()
