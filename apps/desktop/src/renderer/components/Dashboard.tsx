import { useEffect, useMemo, useRef, useState } from "react";
import orvixLogo from "../assets/orvix-logo.png";

const isMac = typeof navigator !== "undefined" && navigator.userAgent.includes("Mac");

function AudioWaveformWell({ dictating }: { dictating: boolean }) {
  const [audioLevel, setAudioLevel] = useState(0);

  useEffect(() => {
    if (!dictating) {
      setAudioLevel(0);
      return;
    }
    return window.orvix.onCoreEvent((ev) => {
      if (ev.type === "audio_level") {
        setAudioLevel(ev.rms);
      } else if (ev.type === "state_changed" && ev.state !== "Dictating") {
        setAudioLevel(0);
      }
    });
  }, [dictating]);

  const norm = Math.min(1, audioLevel * 18);
  return (
    <div className="liquid-glass-well mt-5 flex h-16 items-center gap-[4px] rounded-2xl px-4">
      {Array.from({ length: 32 }).map((_, i) => {
        const centerWeight = 1 - Math.abs(i - 15.5) / 16;
        const active = norm > i / 32;
        const h = dictating ? Math.max(6, Math.round((0.15 + norm * centerWeight) * 44)) : 6;
        return (
          <span
            key={i}
            className={`flex-1 rounded-full transition-[height,background-color] duration-75 ${
              dictating && active
                ? "bg-white shadow-[0_0_8px_rgba(255,255,255,0.45)]"
                : dictating
                  ? "bg-zinc-600"
                  : "bg-zinc-800"
            }`}
            style={{ height: `${h}px` }}
          />
        );
      })}
    </div>
  );
}
import {
  DEFAULT_ORVIX_SETTINGS,
  type AudioDeviceInfo,
  type DictionaryEntry,
  type HistoryRecord,
  type OrvixSettings,
  type OrvixState,
} from "@orvix/shared-types";

type Section =
  | "Home"
  | "History"
  | "Dictionary"
  | "Voice"
  | "Audio"
  | "Commands"
  | "General"
  | "About";

const SECTIONS: { id: Section; path: string }[] = [
  { id: "Home", path: "M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5Z" },
  { id: "History", path: "M12 7v5l3 2M3 12a9 9 0 1 0 3-6.7L3 8m0-4v4h4" },
  { id: "Dictionary", path: "M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21V5.5Zm0 13A2.5 2.5 0 0 1 6.5 16H20" },
  { id: "Voice", path: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3Zm-7 9a7 7 0 0 0 14 0M12 19v3" },
  { id: "Audio", path: "M4 10v4m4-7v10m4-13v16m4-12v8m4-5v2" },
  { id: "Commands", path: "M7 8l4 4-4 4m6 0h5M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z" },
  { id: "General", path: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm7.4-3a7.5 7.5 0 0 0-.1-1l2-1.5-2-3.4-2.3.9a7.7 7.7 0 0 0-1.7-1L15 3.5h-4l-.3 2.5a7.7 7.7 0 0 0-1.7 1L6.7 6.1l-2 3.4 2 1.5a7.5 7.5 0 0 0 0 2l-2 1.5 2 3.4 2.3-.9c.5.4 1.1.7 1.7 1l.3 2.5h4l.3-2.5c.6-.3 1.2-.6 1.7-1l2.3.9 2-3.4-2-1.5c.1-.3.1-.7.1-1Z" },
  { id: "About", path: "M12 16v-4m0-4h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z" },
];

const BUILTIN_COMMANDS = [
  { group: "Submit & Keys", phrase: "Send / Send it / Submit / Enter", action: "Press Enter" },
  { group: "Submit & Keys", phrase: "New line / New paragraph", action: "Insert 1 or 2 line breaks" },
  { group: "Submit & Keys", phrase: "Press escape / Press tab / Next field", action: "Press Escape or Tab" },
  { group: "Shortcuts", phrase: "Press command C / control V / shift A", action: "Modifier + key chord" },
  { group: "Editing", phrase: "Select all / Unselect / Cut / Copy / Paste", action: "Select, deselect, cut, copy, or paste" },
  { group: "Editing", phrase: "Delete the last word / whole line / Start over", action: "Delete word, line, or all" },
  { group: "Apps & Web", phrase: "Open Slack / Cursor / Chrome / VS Code", action: "Launch app or browser fallback" },
  { group: "Apps & Web", phrase: "Open Gmail / youtube.com / x.com", action: "Open site in default browser" },
  { group: "Apps & Web", phrase: "Start a meeting", action: "New Google Meet (meet.new)" },
  { group: "Browser", phrase: "New / Close / Change / Next / Previous tab / Reload", action: "Window tab & refresh control" },
  { group: "System", phrase: "Minimize / Close / Quit this / Show desktop", action: "Window & desktop control" },
  { group: "System", phrase: "Exit / Exit ORVIX / Quit ORVIX", action: "Stop worker and quit ORVIX process" },
  { group: "System", phrase: "Volume up / down / Volume 50 / Mute", action: "±10 pt volume & mute" },
  { group: "System", phrase: "Lock screen", action: "Lock Windows workstation" },
];

const HISTORY_KEY = "orvix.history.v1";
const DICT_KEY = "orvix.dictionary.v1";
const CALIBRATED_KEY = "orvix.calibrated.v1";
const CALIBRATION_PROMPTS = [
  { phrase: "type", hint: "Wake word to start dictation" },
  { phrase: "send it", hint: "Press Enter / Submit" },
  { phrase: "select all", hint: "Select all text in active app" },
  { phrase: "copy", hint: "Copy selected text" },
  { phrase: "paste", hint: "Paste clipboard text" },
  { phrase: "delete", hint: "Delete last word" },
  { phrase: "switch tab", hint: "Switch to next browser/editor tab" },
  { phrase: "change tab", hint: "Switch to next browser/editor tab" },
];

function loadJson<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function NavIcon({ path, active }: { path: string; active: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={active ? 1.9 : 1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`h-4 w-4 shrink-0 ${active ? "text-white" : "text-zinc-500"}`}
    >
      <path d={path} />
    </svg>
  );
}

export function Dashboard() {
  const [section, setSection] = useState<Section>("Home");
  const [state, setState] = useState<OrvixState>("Idle");
  const [settings, setSettings] = useState<OrvixSettings>(DEFAULT_ORVIX_SETTINGS);
  const [pillVisible, setPillVisible] = useState(true);
  const [lastPreview, setLastPreview] = useState("");
  const [finalTranscript, setFinalTranscript] = useState<{ text: string; engine: string } | null>(
    null
  );
  const [devices, setDevices] = useState<AudioDeviceInfo[]>([]);
  const [wakeStatus, setWakeStatus] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [history, setHistory] = useState<HistoryRecord[]>(() => loadJson(HISTORY_KEY, []));
  const [dictionary, setDictionary] = useState<DictionaryEntry[]>(() =>
    loadJson(DICT_KEY, [
      { id: "1", spoken: "postgress", replacement: "PostgreSQL" },
      { id: "2", spoken: "was api", replacement: "WASAPI" },
    ])
  );
  const [newSpoken, setNewSpoken] = useState("");
  const [newReplacement, setNewReplacement] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [adaptiveStats, setAdaptiveStats] = useState({ wakeSamples: 0, vocabCount: 0, sessionsLearned: 0 });
  const [showCalibration, setShowCalibration] = useState<boolean>(
    () => !localStorage.getItem(CALIBRATED_KEY)
  );
  const [calStep, setCalStep] = useState(0);
  const [calListening, setCalListening] = useState(false);
  const [calFeedback, setCalFeedback] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(history.slice(0, 100)));
  }, [history]);

  useEffect(() => {
    localStorage.setItem(DICT_KEY, JSON.stringify(dictionary));
    void window.orvix.sendCommand({
      type: "sync_dictionary",
      entries: dictionary.map((d) => ({ spoken: d.spoken, replacement: d.replacement })),
    });
  }, [dictionary]);

  useEffect(() => {
    void window.orvix.getSnapshot().then((snap) => {
      setState(snap.state);
      setSettings(snap.settings);
    });
    void window.orvix.sendCommand({ type: "list_audio_devices" });
    return window.orvix.onCoreEvent((ev) => {
      if (ev.type === "state_changed") {
        setState(ev.state);
        setErrorMsg(null);
      } else if (ev.type === "transcript_update") {
        if (ev.segment.isFinal) {
          setFinalTranscript({ text: ev.segment.text, engine: ev.segment.engine });
          const nextId =
            typeof crypto !== "undefined" && "randomUUID" in crypto
              ? crypto.randomUUID()
              : `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
          setHistory((prev) =>
            [
              {
                id: nextId,
                timestampIso: new Date().toISOString(),
                mode: "push_to_talk" as const,
                text: ev.segment.text,
                durationMs: 0,
                engine: ev.segment.engine,
              },
              ...prev,
            ].slice(0, 100)
          );
        } else {
          setLastPreview(ev.segment.text);
        }
      } else if (ev.type === "audio_devices") {
        setDevices(ev.devices);
      } else if (ev.type === "wake_enrolled") {
        setWakeStatus(
          ev.sampleCount >= 3
            ? "Wake word 'Type' enrolled (3/3 samples saved locally)."
            : `Recorded sample ${ev.sampleCount}/3 — say "Type" again...`
        );
      } else if (ev.type === "wake_debug") {
        setWakeStatus(
          `Heard: "${ev.heard || "..."}" · Voice match: ${Math.round(ev.similarity * 100)}%`
        );
      } else if (ev.type === "adaptive_stats") {
        setAdaptiveStats({
          wakeSamples: ev.wakeSamples,
          vocabCount: ev.vocabCount,
          sessionsLearned: ev.sessionsLearned,
        });
      } else if (ev.type === "calibration_result") {
        setCalListening(false);
        setCalFeedback(
          ev.heard
            ? `Learned "${ev.phrase}" (heard "${ev.heard}")`
            : `Saved voiceprint for "${ev.phrase}"`
        );
        setCalStep((prev) => {
          if (prev + 1 >= CALIBRATION_PROMPTS.length) {
            localStorage.setItem(CALIBRATED_KEY, "1");
            window.setTimeout(() => setShowCalibration(false), 700);
            return prev;
          }
          return prev + 1;
        });
      } else if (ev.type === "error") {
        setErrorMsg(ev.message);
      }
    });
  }, []);

  const toggleMicPrivacy = () => {
    const next = !settings.micDisabled;
    setSettings((prev) => ({ ...prev, micDisabled: next }));
    void window.orvix.sendCommand({ type: "set_mic_disabled", disabled: next });
  };

  const togglePill = () => {
    const next = !pillVisible;
    setPillVisible(next);
    void window.orvix.togglePill(next);
  };

  const copyText = (id: string, text: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedId(id);
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => setCopiedId(null), 1500);
  };

  const updateSetting = <K extends keyof OrvixSettings>(key: K, value: OrvixSettings[K]) => {
    setSettings((prev) => ({ ...prev, [key]: value }));
    void window.orvix.sendCommand({ type: "update_settings", settings: { [key]: value } });
  };

  const addDictEntry = () => {
    if (!newSpoken.trim() || !newReplacement.trim()) return;
    setDictionary((prev) => [
      { id: `${Date.now()}`, spoken: newSpoken.trim(), replacement: newReplacement.trim() },
      ...prev,
    ]);
    setNewSpoken("");
    setNewReplacement("");
  };

  const totalWords = useMemo(
    () =>
      history.reduce(
        (sum, item) => sum + item.text.trim().split(/\s+/).filter(Boolean).length,
        0
      ),
    [history]
  );

  return (
    <div
      className="flex h-screen overflow-hidden text-zinc-100"
      style={{
        background:
          "radial-gradient(ellipse 75% 55% at 15% -5%, rgba(244,114,182,0.18) 0%, rgba(139,92,246,0.10) 35%, rgba(56,189,248,0.12) 65%, rgba(9,11,18,1) 100%)",
      }}
    >
      {/* Frosted Left Dock */}
      <aside className="flex w-64 shrink-0 flex-col border-r border-white/[0.08] bg-white/[0.025] p-4 backdrop-blur-2xl">
        <div className="mb-6 flex items-center justify-between px-1.5 pt-1">
          <div className="flex items-center gap-3">
            <span className="flex h-9 w-9 items-center justify-center">
              <img src={orvixLogo} alt="ORVIX" className="h-8 w-8 object-contain drop-shadow-[0_0_12px_rgba(255,255,255,0.2)]" />
            </span>
            <div>
              <div className="text-sm font-bold tracking-tight text-white">ORVIX</div>
              <div className="text-[10px] font-medium text-zinc-500">LOCAL VOICE OS</div>
            </div>
          </div>
          <span className="rounded-full border border-white/15 bg-white/[0.06] px-2 py-0.5 font-mono text-[10px] font-semibold text-zinc-300">
            ₹0
          </span>
        </div>

        <nav className="flex flex-1 flex-col gap-1">
          {SECTIONS.map(({ id, path }) => {
            const active = section === id;
            return (
              <button
                key={id}
                onClick={() => setSection(id)}
                className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[13px] font-medium transition-all duration-150 ${
                  active
                    ? "border border-white/15 bg-white/[0.09] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.2)]"
                    : "border border-transparent text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-200"
                }`}
              >
                <NavIcon path={path} active={active} />
                <span>{id}</span>
              </button>
            );
          })}
        </nav>

        <div className="liquid-glass-card rounded-2xl p-3.5 text-xs">
          <div className="flex items-center justify-between text-[11px] font-medium text-zinc-400">
            <span>Engine Status</span>
            <span
              className={`h-2 w-2 rounded-full ${
                state === "Dictating"
                  ? "bg-white shadow-[0_0_10px_#fff]"
                  : state === "WakeListening"
                    ? "animate-pulse bg-zinc-300"
                    : "bg-zinc-600"
              }`}
            />
          </div>
          <div className="mt-1.5 font-mono text-xs font-semibold tracking-tight text-white">
            {state}
          </div>
          <div className="mt-1 text-[10px] text-zinc-500">CPU-only · 100% On-device</div>
        </div>
      </aside>

      {/* Main Workspace */}
      <main className="flex-1 overflow-y-auto px-8 py-7">
        <header className="mb-7 flex items-center justify-between">
          <div>
            <div className="flex items-center gap-2 text-[11px] font-medium uppercase tracking-widest text-zinc-500">
              <span>ORVIX</span>
              <span>/</span>
              <span className="text-zinc-300">{section}</span>
            </div>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-white">{section}</h1>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              onClick={togglePill}
              className="rounded-full border border-white/15 bg-white/[0.05] px-4 py-1.5 text-xs font-medium text-zinc-200 backdrop-blur-md transition hover:border-white/30 hover:bg-white/[0.1]"
            >
              {pillVisible ? "Hide Pill" : "Show Pill"}
            </button>
            <button
              onClick={toggleMicPrivacy}
              className={`rounded-full border px-4 py-1.5 text-xs font-semibold transition ${
                settings.micDisabled
                  ? "border-white/20 bg-white/[0.06] text-zinc-300 hover:bg-white/[0.12]"
                  : "border-white bg-white text-black shadow-[0_0_20px_rgba(255,255,255,0.2)] hover:bg-zinc-200"
              }`}
            >
              {settings.micDisabled ? "Mic Muted (Private)" : "● Mic Live"}
            </button>
          </div>
        </header>

        {errorMsg && (
          <div className="liquid-glass-card mb-5 rounded-2xl border-white/25 px-4 py-3 text-xs text-zinc-100">
            {errorMsg}
          </div>
        )}

        {section === "Home" && (
          <div className="grid grid-cols-12 gap-5">
            {/* Hero Recorder Bento (7 cols) */}
            <div className="liquid-glass-card col-span-12 rounded-[22px] p-6 lg:col-span-7">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-base font-semibold tracking-tight text-white">
                    Live Voice Studio
                  </h2>
                  <p className="mt-0.5 text-xs text-zinc-400">
                    Hold{" "}
                    <kbd className="rounded-md border border-white/15 bg-white/10 px-1.5 py-0.5 font-mono text-[11px] text-white">
                      {isMac ? "Right Option" : "Right Alt"}
                    </kbd>{" "}
                    anywhere, or say{" "}
                    <span className="font-medium text-white">“{settings.wakePhrase}”</span>
                  </p>
                </div>
                <span className="rounded-full border border-white/15 bg-white/[0.06] px-2.5 py-1 font-mono text-[10px] font-medium text-zinc-300">
                  16 kHz · MONO
                </span>
              </div>

              {/* Recessed Audio Well */}
              <AudioWaveformWell dictating={state === "Dictating"} />

              {/* Segmented Controls */}
              <div className="mt-5 flex flex-wrap items-center gap-2.5">
                <button
                  onClick={() => void window.orvix.sendCommand({ type: "start_push_to_talk" })}
                  className="rounded-full bg-white px-4 py-2 text-xs font-semibold text-black shadow-[0_0_18px_rgba(255,255,255,0.18)] transition hover:bg-zinc-200"
                >
                  Start Dictation
                </button>
                <button
                  onClick={() => void window.orvix.sendCommand({ type: "stop_push_to_talk" })}
                  className="rounded-full border border-white/15 bg-white/[0.06] px-4 py-2 text-xs font-medium text-zinc-200 transition hover:bg-white/[0.12]"
                >
                  Stop &amp; Finalize
                </button>
                <button
                  onClick={() => {
                    setCalStep(0);
                    setCalFeedback(null);
                    setCalListening(false);
                    setShowCalibration(true);
                  }}
                  className="rounded-full border border-white/10 bg-black/40 px-4 py-2 text-xs font-medium text-zinc-300 transition hover:border-white/25 hover:text-white"
                >
                  Voice Setup
                </button>
              </div>

              {wakeStatus && (
                <div className="liquid-glass-well mt-4 rounded-xl px-3.5 py-2.5 font-mono text-[11px] text-zinc-300">
                  {wakeStatus}
                </div>
              )}

              {lastPreview && (
                <div className="liquid-glass-well mt-3 rounded-xl px-3.5 py-2.5 text-xs text-zinc-400">
                  <span className="mr-2 font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                    Live
                  </span>
                  <span className="text-zinc-100">{lastPreview}</span>
                </div>
              )}

              {finalTranscript && (
                <div className="mt-3 rounded-2xl border border-white/20 bg-white/[0.07] p-4 text-xs text-white">
                  <div className="mb-1.5 flex items-center justify-between font-mono text-[10px] uppercase tracking-wider text-zinc-400">
                    <span>Finalized · {finalTranscript.engine}</span>
                    <button
                      onClick={() => copyText("latest", finalTranscript.text)}
                      className="rounded-full border border-white/15 bg-white/10 px-2.5 py-0.5 text-zinc-200 hover:bg-white/20"
                    >
                      {copiedId === "latest" ? "✓ Copied" : "Copy"}
                    </button>
                  </div>
                  <p className="text-[13px] leading-relaxed text-white">{finalTranscript.text}</p>
                </div>
              )}
            </div>

            {/* Right Telemetry Bento Column (5 cols) */}
            <div className="col-span-12 flex flex-col gap-5 lg:col-span-5">
              <div className="grid grid-cols-2 gap-4">
                <div className="liquid-glass-card rounded-[22px] p-5">
                  <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                    Words
                  </div>
                  <div className="mt-2 font-mono text-3xl font-semibold tabular-nums tracking-tight text-white">
                    {totalWords}
                  </div>
                </div>
                <div className="liquid-glass-card rounded-[22px] p-5">
                  <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                    Sessions
                  </div>
                  <div className="mt-2 font-mono text-3xl font-semibold tabular-nums tracking-tight text-white">
                    {history.length}
                  </div>
                </div>
              </div>

              <div className="liquid-glass-card flex-1 rounded-[22px] p-5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  Local Hybrid Stack
                </h3>
                <ul className="mt-4 space-y-3 text-xs text-zinc-400">
                  <li className="flex items-center justify-between border-b border-white/[0.06] pb-2.5">
                    <span>Streaming Pill</span>
                    <span className="font-mono text-zinc-200">Moonshine Small</span>
                  </li>
                  <li className="flex items-center justify-between border-b border-white/[0.06] pb-2.5">
                    <span>Final Refiner</span>
                    <span className="font-mono text-zinc-200">whisper.cpp base.en</span>
                  </li>
                  <li className="flex items-center justify-between border-b border-white/[0.06] pb-2.5">
                    <span>Text Insertion</span>
                    <span className="font-mono text-zinc-200">
                      {isMac ? "macOS Paste / CGEvent" : "Win32 SendInput"}
                    </span>
                  </li>
                  <li className="flex items-center justify-between border-b border-white/[0.06] pb-2.5">
                    <span>Adaptive Learning</span>
                    <span className="font-mono text-zinc-200">
                      {adaptiveStats.wakeSamples} voice · {adaptiveStats.vocabCount} vocab
                    </span>
                  </li>
                  <li className="flex items-center justify-between">
                    <span>Operating Cost</span>
                    <span className="font-mono font-semibold text-white">₹0 · Offline</span>
                  </li>
                </ul>
              </div>
            </div>
          </div>
        )}

        {section === "History" && (
          <div className="liquid-glass-card rounded-[22px] p-6">
            <div className="mb-4 flex items-center justify-between">
              <span className="text-sm font-semibold text-white">Transcription Timeline</span>
              {history.length > 0 && (
                <button
                  onClick={() => setHistory([])}
                  className="rounded-full border border-white/15 bg-white/[0.05] px-3.5 py-1 text-xs text-zinc-300 hover:bg-white/[0.1]"
                >
                  Clear All
                </button>
              )}
            </div>
            {history.length === 0 ? (
              <p className="text-xs text-zinc-500">No dictations recorded yet.</p>
            ) : (
              <ul className="space-y-3">
                {history.map((h) => (
                  <li key={h.id} className="liquid-glass-well rounded-2xl p-4 text-xs">
                    <div className="mb-1.5 flex items-center justify-between font-mono text-[10px] text-zinc-500">
                      <span>
                        {new Date(h.timestampIso).toLocaleTimeString()} · {h.engine}
                      </span>
                      <button
                        onClick={() => copyText(h.id, h.text)}
                        className="rounded-full border border-white/10 bg-white/[0.06] px-2.5 py-0.5 text-zinc-300 hover:text-white"
                      >
                        {copiedId === h.id ? "✓ Copied" : "Copy"}
                      </button>
                    </div>
                    <p className="text-[13px] leading-relaxed text-zinc-100">{h.text}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {section === "Dictionary" && (
          <div className="liquid-glass-card rounded-[22px] p-6">
            <h2 className="text-sm font-semibold text-white">Personal Dictionary</h2>
            <p className="mt-1 text-xs text-zinc-400">
              Custom technical terms and spoken-to-written replacements stored locally.
            </p>
            <div className="mt-4 flex gap-2.5">
              <input
                value={newSpoken}
                onChange={(e) => setNewSpoken(e.target.value)}
                placeholder="Spoken (e.g. postgress)"
                className="liquid-glass-well flex-1 rounded-xl px-3.5 py-2 text-xs text-white placeholder-zinc-500 focus:border-white/30 focus:outline-none"
              />
              <input
                value={newReplacement}
                onChange={(e) => setNewReplacement(e.target.value)}
                placeholder="Written (e.g. PostgreSQL)"
                className="liquid-glass-well flex-1 rounded-xl px-3.5 py-2 text-xs text-white placeholder-zinc-500 focus:border-white/30 focus:outline-none"
              />
              <button
                onClick={addDictEntry}
                className="rounded-xl bg-white px-5 py-2 text-xs font-semibold text-black hover:bg-zinc-200"
              >
                Add
              </button>
            </div>
            <ul className="mt-4 space-y-2 text-xs">
              {dictionary.map((d) => (
                <li
                  key={d.id}
                  className="liquid-glass-well flex items-center justify-between rounded-xl px-4 py-3"
                >
                  <span>
                    <span className="text-zinc-400">{d.spoken}</span>
                    <span className="mx-2.5 text-zinc-600">→</span>
                    <span className="font-medium text-white">{d.replacement}</span>
                  </span>
                  <button
                    onClick={() => setDictionary((prev) => prev.filter((x) => x.id !== d.id))}
                    className="text-zinc-500 hover:text-white"
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {section === "Voice" && (
          <div className="liquid-glass-card space-y-5 rounded-[22px] p-6 text-xs">
            <h2 className="text-sm font-semibold text-white">Voice Activation</h2>
            <div className="flex items-center justify-between border-b border-white/[0.08] pb-4">
              <div>
                <div className="font-medium text-zinc-200">Wake Phrase</div>
                <div className="text-zinc-500">Hands-free activation trigger</div>
              </div>
              <input
                value={settings.wakePhrase}
                onChange={(e) => updateSetting("wakePhrase", e.target.value)}
                className="liquid-glass-well w-40 rounded-xl px-3.5 py-2 text-white focus:border-white/30 focus:outline-none"
              />
            </div>
            <div className="flex items-center justify-between">
              <div>
                <div className="font-medium text-zinc-200">Silence Endpointing</div>
                <div className="text-zinc-500">
                  Auto-finalize after pause ({settings.silenceEndpointMs} ms)
                </div>
              </div>
              <input
                type="range"
                min={800}
                max={3000}
                step={100}
                value={settings.silenceEndpointMs}
                onChange={(e) => updateSetting("silenceEndpointMs", Number(e.target.value))}
                className="accent-white"
              />
            </div>
          </div>
        )}

        {section === "Audio" && (
          <div className="liquid-glass-card rounded-[22px] p-6 text-sm text-zinc-300">
            <div className="flex items-center justify-between">
              <p className="font-semibold text-white">Input Microphones (16 kHz Mono)</p>
              <button
                onClick={() => void window.orvix.sendCommand({ type: "list_audio_devices" })}
                className="rounded-full border border-white/15 bg-white/[0.06] px-3.5 py-1 text-xs text-zinc-200 hover:bg-white/[0.12]"
              >
                Refresh
              </button>
            </div>
            <ul className="mt-4 space-y-2 text-xs">
              {devices.map((d) => (
                <li
                  key={d.id}
                  className="liquid-glass-well flex items-center justify-between rounded-xl px-4 py-3"
                >
                  <span className="text-zinc-200">{d.name}</span>
                  <span className="font-mono text-zinc-400">
                    {d.sampleRateHz} Hz {d.isDefault ? "• Default" : ""}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {section === "Commands" && (
          <div className="grid gap-3 md:grid-cols-2">
            {BUILTIN_COMMANDS.map((c) => (
              <div
                key={c.phrase}
                className="liquid-glass-card flex flex-col justify-between rounded-2xl p-4 text-xs"
              >
                <span className="mb-1 font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                  {c.group}
                </span>
                <div className="font-semibold text-white">“{c.phrase}”</div>
                <div className="mt-1 text-zinc-400">{c.action}</div>
              </div>
            ))}
          </div>
        )}

        {(section === "General" || section === "About") && (
          <div className="liquid-glass-card rounded-[22px] p-6 text-xs text-zinc-400">
            <p className="text-sm font-semibold text-white">ORVIX v0.1.0</p>
            <p className="mt-2 leading-relaxed">
              Local-only Windows &amp; macOS voice typing &amp; control application. Powered by
              Moonshine Voice (MIT) and whisper.cpp (MIT) with ₹0 recurring API cost.
            </p>
          </div>
        )}
      </main>

      {showCalibration && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-md">
          <div className="liquid-glass-card w-full max-w-md rounded-3xl p-6 text-zinc-100">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[10px] uppercase tracking-wider text-pink-300">
                First-Run Voice Setup · {calStep + 1}/{CALIBRATION_PROMPTS.length}
              </span>
              <button
                onClick={() => {
                  localStorage.setItem(CALIBRATED_KEY, "1");
                  setShowCalibration(false);
                }}
                className="text-xs text-zinc-400 hover:text-white"
              >
                Skip
              </button>
            </div>
            <h2 className="mt-2 text-lg font-semibold text-white">
              Teach ORVIX your voice
            </h2>
            <p className="mt-1 text-xs text-zinc-400">
              Click Record and say the phrase below at your normal volume so ORVIX learns your
              exact pronunciation locally.
            </p>

            <div className="liquid-glass-well mt-5 rounded-2xl p-5 text-center">
              <div className="text-xs text-zinc-400">
                {CALIBRATION_PROMPTS[calStep].hint}
              </div>
              <div className="mt-1 text-2xl font-semibold tracking-tight text-white">
                “{CALIBRATION_PROMPTS[calStep].phrase}”
              </div>
            </div>

            {calFeedback && (
              <p className="mt-3 text-center font-mono text-[11px] text-sky-300">
                {calFeedback}
              </p>
            )}

            <div className="mt-5 flex items-center gap-3">
              <button
                disabled={calListening}
                onClick={() => {
                  setCalListening(true);
                  setCalFeedback(`Listening for "${CALIBRATION_PROMPTS[calStep].phrase}"...`);
                  void window.orvix.sendCommand({
                    type: "calibrate_phrase",
                    phrase: CALIBRATION_PROMPTS[calStep].phrase,
                  });
                }}
                className="flex-1 rounded-full bg-white py-2.5 text-xs font-semibold text-black transition hover:bg-zinc-200 disabled:opacity-50"
              >
                {calListening
                  ? `Say "${CALIBRATION_PROMPTS[calStep].phrase}" now...`
                  : `Record "${CALIBRATION_PROMPTS[calStep].phrase}"`}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
