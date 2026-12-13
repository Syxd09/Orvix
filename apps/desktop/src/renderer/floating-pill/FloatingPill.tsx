import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import type { OrvixState } from "@orvix/shared-types";
import orvixLogo from "../assets/orvix-logo.png";

// 11 symmetric center-peaked bars matching the reference audio-recorder silhouette
const BAR_COUNT = 11;
const BAR_WEIGHTS = [0.34, 0.48, 0.64, 0.80, 0.94, 1.0, 0.94, 0.80, 0.64, 0.48, 0.34];

function formatTimer(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function PillWaveform({ isRecording, isFinalizing }: { isRecording: boolean; isFinalizing: boolean }) {
  const [waveBars, setWaveBars] = useState<number[]>(() => Array(BAR_COUNT).fill(0.12));

  useEffect(() => {
    if (!isRecording) {
      setWaveBars(Array(BAR_COUNT).fill(0.12));
      return;
    }
    return window.orvix.onCoreEvent((ev) => {
      if (ev.type === "audio_level") {
        const norm = Math.min(1, Math.max(0.12, ev.rms * 15));
        setWaveBars((prev) => [...prev.slice(1), norm]);
      }
    });
  }, [isRecording]);

  if (!isRecording && !isFinalizing) return null;

  return (
    <div className="animate-state-swap flex h-4 shrink-0 items-center gap-[2px]">
      {waveBars.map((val, idx) => {
        const level = isRecording
          ? Math.max(0.22, Math.min(1, val * BAR_WEIGHTS[idx]))
          : 0.25 + (idx % 2) * 0.15;
        const heightPx = Math.round(level * 14);
        const isCenter = idx >= 4 && idx <= 6;
        return (
          <span
            key={idx}
            className={`w-[2px] rounded-full transition-[height,background-color] duration-75 ${
              isRecording
                ? isCenter || level > 0.55
                  ? "bg-white"
                  : "bg-zinc-400"
                : "animate-pulse bg-zinc-400"
            }`}
            style={{ height: `${heightPx}px` }}
          />
        );
      })}
    </div>
  );
}

export function FloatingPill() {
  const [state, setState] = useState<OrvixState>("Idle");
  const [liveText, setLiveText] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [cmdFeedback, setCmdFeedback] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);

  useEffect(() => {
    void window.orvix.getSnapshot().then((snap) => setState(snap.state));
    return window.orvix.onCoreEvent((ev) => {
      if (ev.type === "state_changed") {
        setState(ev.state);
        if (ev.state === "Dictating") {
          setElapsedSec(0);
          setLiveText("");
          setErrorMsg(null);
          setCmdFeedback(null);
        } else if (ev.state === "Idle" || ev.state === "WakeListening") {
          setLiveText("");
          setErrorMsg(null);
        }
      } else if (ev.type === "transcript_update") {
        setLiveText(ev.segment.text);
      } else if (ev.type === "text_inserted" && ev.targetApp && (ev.targetApp.includes(":") || ev.targetApp.startsWith("app:"))) {
        setCmdFeedback(ev.text);
        window.setTimeout(() => setCmdFeedback(null), 1300);
      } else if (ev.type === "error") {
        setErrorMsg(ev.message);
      }
    });
  }, []);

  useEffect(() => {
    if (state !== "Dictating") return;
    const id = window.setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, [state]);

  const isRecording = state === "Dictating" || state === "PushListening";
  const isFinalizing = state === "Finalizing";
  const isInserting = state === "Inserting";
  const isExpanded = isRecording && liveText.length > 35;
  const isIdleTucked = !isRecording && !isFinalizing && !isInserting && !errorMsg && !cmdFeedback;

  return (
    <div className="flex h-full w-full items-center justify-center">
      <motion.div
        layout
        initial={{ opacity: 0 }}
        animate={{
          opacity: isIdleTucked ? 0.85 : 1,
        }}
        whileHover={{ opacity: 1 }}
        transition={{ type: "spring", stiffness: 420, damping: 32, mass: 0.7 }}
        className={`samsung-pill-ring h-full w-full ${
          isExpanded ? "rounded-[20px]" : "rounded-full"
        }`}
        style={{ WebkitAppRegion: "drag" } as React.CSSProperties}
      >
        <div
          className={`liquid-glass-pill flex h-full w-full items-center gap-2.5 ${
            isExpanded ? "rounded-[18.5px] px-4 py-2.5" : "rounded-full px-3 py-1.5"
          }`}
        >
          {/* Transparent ORVIX Logo */}
          <div className="relative flex h-5 w-5 shrink-0 items-center justify-center">
            {state === "WakeListening" && !isIdleTucked && (
              <span className="animate-wake-halo absolute inset-0 rounded-full bg-gradient-to-tr from-pink-400/35 to-sky-400/35" />
            )}
            {isRecording && (
              <span className="animate-record-ring absolute -inset-1 rounded-full bg-gradient-to-tr from-pink-400/50 to-sky-400/50" />
            )}
            <img
              src={orvixLogo}
              alt="ORVIX"
              className={`relative h-5 w-5 object-contain drop-shadow-[0_1px_6px_rgba(255,255,255,0.22)] transition-transform duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] ${
                isRecording ? "scale-110" : "scale-100"
              }`}
              draggable={false}
            />
          </div>

          {/* Audio Recorder Symmetric Waveform */}
          <PillWaveform isRecording={isRecording} isFinalizing={isFinalizing} />

          {/* Text / Status Area with Framer Motion smooth state transitions */}
          <div className="min-w-0 flex-1 overflow-hidden">
            <AnimatePresence mode="wait">
              <motion.div
                key={cmdFeedback ? `cmd-${cmdFeedback}` : state}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
              >
                {errorMsg ? (
                  <p className="truncate text-[10px] font-medium text-zinc-200">{errorMsg}</p>
                ) : cmdFeedback ? (
                  <p className="truncate text-[11px] font-medium text-sky-200">{cmdFeedback}</p>
                ) : isRecording ? (
                  liveText ? (
                    <p
                      className={`text-[11px] font-medium leading-snug text-white ${
                        isExpanded ? "line-clamp-3 whitespace-pre-wrap break-words" : "truncate"
                      }`}
                    >
                      {liveText}
                    </p>
                  ) : (
                    <p className="font-mono text-[10px] font-medium text-zinc-200">
                      {formatTimer(elapsedSec)}
                    </p>
                  )
                ) : isFinalizing ? (
                  <p className="truncate text-[11px] font-medium text-zinc-200">Refining...</p>
                ) : isInserting ? (
                  <p className="truncate text-[11px] font-medium text-white">Inserted</p>
                ) : state === "WakeListening" ? (
                  <p className="truncate text-[11px] font-medium text-zinc-200">Listening...</p>
                ) : (
                  <p className="truncate text-[11px] font-medium text-zinc-300">Getting ready...</p>
                )}
              </motion.div>
            </AnimatePresence>
          </div>

          {/* Compact Timer Pill when Dictating with Text */}
          {isRecording && liveText && (
            <span className="shrink-0 rounded-full border border-white/15 bg-white/10 px-1.5 py-0.5 font-mono text-[9px] font-medium text-zinc-200">
              {formatTimer(elapsedSec)}
            </span>
          )}
        </div>
      </motion.div>
    </div>
  );
}
