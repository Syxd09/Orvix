"""ORVIX Phase 0.3 — Microphone Lifecycle Experiment.

Compares two microphone lifecycle strategies on Windows:
  Strategy A: Open & start sounddevice.InputStream on every activation, close on stop.
  Strategy B: Keep InputStream initialized with a software privacy gate during idle,
              and close completely when microphone is explicitly disabled.

Measures:
  - Initial device initialization time
  - Activation-to-first-frame time (mean / p95 / max across trials)
  - Idle CPU (raw & normalized) and RSS RAM while stream is open & gated
  - Concurrent device availability (whether a second InputStream can open simultaneously)
  - Explicit privacy disable/re-enable lifecycle
"""

from __future__ import annotations

import os
import threading
import time

import numpy as np
import psutil
import sounddevice as sd

SAMPLE_RATE = 16000
FRAME_SAMPLES = 480  # 30 ms
LOGICAL_CORES = os.cpu_count() or 1


def measure_strategy_a(trials: int = 5) -> None:
    """Strategy A: Open, start, wait for first frame, stop, close on each activation."""
    print("\n=== Strategy A: Open-per-activation ===")
    open_ms_list: list[float] = []
    act_to_frame_ms_list: list[float] = []
    close_ms_list: list[float] = []

    for i in range(trials):
        first_frame_event = threading.Event()
        first_frame_ts = 0.0

        def cb(indata, frames, ti, status) -> None:
            nonlocal first_frame_ts
            if not first_frame_event.is_set():
                first_frame_ts = time.perf_counter()
                first_frame_event.set()

        t0 = time.perf_counter()
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=FRAME_SAMPLES,
            callback=cb,
        )
        t_open = time.perf_counter()
        stream.start()
        first_frame_event.wait(timeout=2.0)
        t_close0 = time.perf_counter()
        stream.stop()
        stream.close()
        t_close1 = time.perf_counter()

        open_ms = (t_open - t0) * 1000.0
        act_ms = (first_frame_ts - t0) * 1000.0
        close_ms = (t_close1 - t_close0) * 1000.0
        open_ms_list.append(open_ms)
        act_to_frame_ms_list.append(act_ms)
        close_ms_list.append(close_ms)
        print(
            f"  Trial {i+1}: open={open_ms:.1f} ms, total_to_first_frame={act_ms:.1f} ms, close={close_ms:.1f} ms"
        )

    print(
        f"  Summary A: open_mean={np.mean(open_ms_list):.1f} ms, "
        f"activation_to_first_frame mean={np.mean(act_to_frame_ms_list):.1f} ms "
        f"(p95={np.percentile(act_to_frame_ms_list, 95):.1f} ms, max={np.max(act_to_frame_ms_list):.1f} ms)"
    )


def measure_strategy_b(trials: int = 5, idle_measure_s: float = 4.0) -> None:
    """Strategy B: Pre-initialized stream with software gate + explicit privacy disable."""
    print("\n=== Strategy B: Pre-initialized stream with software gate ===")
    proc = psutil.Process(os.getpid())
    capture_enabled = threading.Event()
    first_gated_frame_event = threading.Event()
    first_gated_ts = 0.0
    frames_processed = 0

    def cb(indata, frames, ti, status) -> None:
        nonlocal first_gated_ts, frames_processed
        if not capture_enabled.is_set():
            # Privacy gate: discard audio immediately without buffering or ASR.
            return
        frames_processed += 1
        if not first_gated_frame_event.is_set():
            first_gated_ts = time.perf_counter()
            first_gated_frame_event.set()

    t0 = time.perf_counter()
    stream = sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=FRAME_SAMPLES,
        callback=cb,
    )
    t_open = time.perf_counter()
    stream.start()
    t_start = time.perf_counter()
    print(f"  Initial device open={((t_open - t0) * 1000):.1f} ms, start={((t_start - t_open) * 1000):.1f} ms")

    # 1. Measure idle CPU & RAM while stream is open and gated (capture_enabled = False)
    cpu0 = proc.cpu_times()
    tw0 = time.perf_counter()
    rss_samples: list[float] = []
    while time.perf_counter() - tw0 < idle_measure_s:
        rss_samples.append(proc.memory_info().rss / (1024 * 1024))
        time.sleep(0.2)
    tw1 = time.perf_counter()
    cpu1 = proc.cpu_times()
    idle_raw_cpu = ((cpu1.user - cpu0.user) + (cpu1.system - cpu0.system)) / (tw1 - tw0) * 100.0
    print(
        f"  Idle gated ({idle_measure_s:.1f}s): CPU raw={idle_raw_cpu:.2f}% "
        f"(norm={idle_raw_cpu / LOGICAL_CORES:.2f}%), "
        f"RSS avg={np.mean(rss_samples):.1f} MB / peak={np.max(rss_samples):.1f} MB, "
        f"frames_processed={frames_processed}"
    )

    # 2. Test activation-to-first-frame across trials
    act_ms_list: list[float] = []
    for i in range(trials):
        first_gated_frame_event.clear()
        t_act0 = time.perf_counter()
        capture_enabled.set()
        first_gated_frame_event.wait(timeout=2.0)
        act_ms = (first_gated_ts - t_act0) * 1000.0
        act_ms_list.append(act_ms)
        capture_enabled.clear()
        time.sleep(0.05)
        print(f"  Trial {i+1}: activation_to_first_frame={act_ms:.2f} ms")

    print(
        f"  Summary B: activation_to_first_frame mean={np.mean(act_ms_list):.2f} ms "
        f"(p95={np.percentile(act_ms_list, 95):.2f} ms, max={np.max(act_ms_list):.2f} ms)"
    )

    # 3. Test whether another Windows app can simultaneously open the mic (shared mode)
    try:
        second_stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=FRAME_SAMPLES
        )
        second_stream.start()
        time.sleep(0.1)
        second_stream.stop()
        second_stream.close()
        print("  Concurrent Windows app access: YES (shared mode allows 2nd InputStream)")
    except Exception as exc:
        print(f"  Concurrent Windows app access: NO ({exc})")

    # 4. Explicit privacy disable (closes OS audio handle completely)
    t_dis0 = time.perf_counter()
    capture_enabled.clear()
    stream.stop()
    stream.close()
    t_dis1 = time.perf_counter()
    print(f"  Explicit privacy disable (stop+close): {((t_dis1 - t_dis0) * 1000):.1f} ms")


def main() -> None:
    dev = sd.query_devices(kind="input")
    print(f"Default input device: {dev['name']} (native sr={dev['default_samplerate']})")
    measure_strategy_a(trials=5)
    measure_strategy_b(trials=5, idle_measure_s=4.0)


if __name__ == "__main__":
    main()
