import { useEffect, useState } from "react";
import orvixLogo from "./assets/orvix-logo.png";

const BAR_WEIGHTS = [0.34, 0.48, 0.64, 0.80, 0.94, 1.0, 0.94, 0.80, 0.64, 0.48, 0.34];

const HOW_IT_WORKS = [
  {
    step: "01",
    title: "Activate Instantly",
    desc: "Hold Right Alt anywhere on Windows or say “Type” hands-free. Pre-initialized shared-mode audio captures your first frame in ~12.5 ms.",
  },
  {
    step: "02",
    title: "Live Liquid Glass Pill",
    desc: "Moonshine Small Streaming transcribes in real time inside a non-focus-stealing pill without typing messy interim words into your app.",
  },
  {
    step: "03",
    title: "Refine & Insert Safely",
    desc: "Release Right Alt (or pause 1.5s). whisper.cpp base.en-q5_1 refines multi-sentence speech and Win32 SendInput types it into your active window.",
  },
];

const COMMAND_GROUPS = [
  { cat: "Submit & Keys", items: ["“send it” / “enter”", "“new line” / “new paragraph”", "“press escape” / “next field”"] },
  { cat: "Chords & Editing", items: ["“select all” / “copy” / “paste”", "“press command c” (Ctrl+C)", "“delete the last word” / “start over”"] },
  { cat: "Apps & Web", items: ["“open Slack” / “open Cursor”", "“open Gmail” / “youtube dot com”", "“start a meeting” (meet.new)"] },
  { cat: "System & Audio", items: ["“new tab” / “close tab” / “reload”", "“volume up” / “volume 50” / “mute”", "“exit orvix” (quit app) / “lock screen”"] },
];

export function App() {
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const id = window.setInterval(() => setTick((t) => t + 1), 140);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div
      className="min-h-screen text-zinc-100"
      style={{
        background:
          "radial-gradient(ellipse 75% 45% at 50% -10%, rgba(255,255,255,0.11) 0%, rgba(12,12,15,1) 50%, rgba(5,5,7,1) 100%)",
      }}
    >
      {/* Floating Navbar */}
      <header className="sticky top-4 z-50 mx-auto max-w-5xl px-4">
        <nav className="liquid-glass flex items-center justify-between rounded-full px-5 py-2.5">
          <a href="#" className="flex items-center gap-2.5">
            <img src={orvixLogo} alt="ORVIX" className="h-8 w-8 object-contain" />
            <span className="text-sm font-bold tracking-tight text-white">ORVIX</span>
          </a>
          <div className="hidden items-center gap-6 text-xs font-medium text-zinc-400 md:flex">
            <a href="#how-it-works" className="hover:text-white">How It Works</a>
            <a href="#commands" className="hover:text-white">Commands</a>
            <a href="#docs" className="hover:text-white">Docs</a>
            <a href="#pricing" className="hover:text-white">Pricing</a>
          </div>
          <a
            href="https://orvix-voice.web.app/downloads/ORVIX-Setup-0.1.0-win.zip"
            download="ORVIX-Setup-0.1.0-win.zip"
            className="rounded-full bg-white px-4 py-1.5 text-xs font-semibold text-black transition hover:bg-zinc-200"
          >
            Download
          </a>
        </nav>
      </header>

      {/* Hero */}
      <section className="mx-auto max-w-5xl px-6 pb-20 pt-20 text-center">
        <div className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/[0.05] px-3.5 py-1 text-[11px] font-medium text-zinc-300">
          <span className="h-1.5 w-1.5 rounded-full bg-white" />
          Windows 10/11 · CPU-Only · ₹0 Recurring Cost
        </div>
        <h1 className="mx-auto mt-6 max-w-3xl text-4xl font-semibold tracking-tight text-white sm:text-6xl">
          Voice typing &amp; control that stays on your device.
        </h1>
        <p className="mx-auto mt-5 max-w-2xl text-sm leading-relaxed text-zinc-400 sm:text-base">
          Hold <span className="text-zinc-200">Right Alt</span> or say{" "}
          <span className="text-zinc-200">“Type”</span>. See live words in a Liquid Glass
          floating pill powered by local Moonshine &amp; whisper.cpp, then insert cleanly into any
          Windows app.
        </p>

        {/* Live Animated Pill Showcase */}
        <div className="mx-auto mt-10 flex max-w-md justify-center">
          <div className="liquid-pill flex w-full items-center gap-3.5 rounded-full px-4 py-2.5 text-left">
            <img src={orvixLogo} alt="ORVIX" className="h-8 w-8 shrink-0 object-contain drop-shadow-[0_0_10px_rgba(255,255,255,0.22)]" />
            <div className="flex h-6 shrink-0 items-center gap-[3.5px]">
              {BAR_WEIGHTS.map((w, i) => {
                const wave = 0.35 + 0.65 * Math.abs(Math.sin(tick * 0.6 + i * 0.55));
                const h = Math.round(w * wave * 22);
                return (
                  <span
                    key={i}
                    className={`w-[3px] rounded-full transition-all duration-100 ${
                      i >= 4 && i <= 6 ? "bg-white" : "bg-zinc-400"
                    }`}
                    style={{ height: `${Math.max(5, h)}px` }}
                  />
                );
              })}
            </div>
            <span className="flex-1 truncate text-xs font-medium text-zinc-200">
              Open Chrome and go to github.com...
            </span>
            <span className="rounded-full border border-white/15 bg-white/10 px-2 py-0.5 font-mono text-[10px] text-zinc-300">
              0:04
            </span>
          </div>
        </div>

        <div className="mt-9 flex flex-wrap items-center justify-center gap-3">
          <a
            href="https://orvix-voice.web.app/downloads/ORVIX-Setup-0.1.0-win.zip"
            download="ORVIX-Setup-0.1.0-win.zip"
            className="rounded-full bg-white px-6 py-3 text-sm font-semibold text-black shadow-[0_0_28px_rgba(255,255,255,0.22)] transition hover:bg-zinc-200"
          >
            Download for Windows (.zip)
          </a>
          <a
            href="https://github.com/Syxd09/Orvix/releases/latest/download/ORVIX-0.1.0-arm64.dmg"
            download="ORVIX-0.1.0-arm64.dmg"
            className="rounded-full border border-white/20 bg-white/[0.07] px-6 py-3 text-sm font-semibold text-white transition hover:bg-white/[0.14]"
          >
            Download for Mac (Apple Silicon)
          </a>
          <a
            href="https://github.com/Syxd09/Orvix/releases/latest/download/ORVIX-0.1.0-x64.dmg"
            download="ORVIX-0.1.0-x64.dmg"
            className="rounded-full border border-white/15 bg-white/[0.04] px-5 py-3 text-sm font-medium text-white/85 transition hover:bg-white/[0.12]"
          >
            Mac (Intel .dmg)
          </a>
          <a
            href="#docs"
            className="rounded-full border border-white/10 bg-white/[0.03] px-5 py-3 text-sm font-medium text-zinc-300 transition hover:bg-white/[0.08]"
          >
            Docs
          </a>
        </div>
        <p className="mt-3 font-mono text-[11px] text-zinc-500">
          Windows: extract ZIP &amp; run ORVIX-Setup-0.1.0.exe · Mac: open .dmg, drag to Applications, then Right-click → Open (or run <code className="text-zinc-300">xattr -cr /Applications/ORVIX.app</code>)
        </p>
      </section>

      {/* How It Works */}
      <section id="how-it-works" className="mx-auto max-w-5xl px-6 py-16">
        <h2 className="text-2xl font-semibold tracking-tight text-white">How It Works</h2>
        <div className="mt-7 grid gap-5 md:grid-cols-3">
          {HOW_IT_WORKS.map((item) => (
            <div key={item.step} className="liquid-glass rounded-[22px] p-6">
              <div className="font-mono text-xs font-semibold text-zinc-500">{item.step}</div>
              <h3 className="mt-2 text-base font-semibold text-white">{item.title}</h3>
              <p className="mt-2 text-xs leading-relaxed text-zinc-400">{item.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Voice Commands */}
      <section id="commands" className="mx-auto max-w-5xl px-6 py-16">
        <h2 className="text-2xl font-semibold tracking-tight text-white">
          Allowlisted Voice Commands
        </h2>
        <p className="mt-2 text-xs text-zinc-400">
          Say commands directly while idle or at the end of dictation. Fixed allowlist — never runs
          arbitrary shell scripts.
        </p>
        <div className="mt-7 grid gap-4 md:grid-cols-2">
          {COMMAND_GROUPS.map((g) => (
            <div key={g.cat} className="liquid-glass rounded-[22px] p-5">
              <div className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                {g.cat}
              </div>
              <ul className="mt-3 space-y-2 text-xs text-zinc-200">
                {g.items.map((cmd) => (
                  <li key={cmd} className="border-b border-white/[0.06] pb-1.5 last:border-none">
                    {cmd}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>

      {/* Docs / Technical Specs */}
      <section id="docs" className="mx-auto max-w-5xl px-6 py-16">
        <div className="liquid-glass rounded-[24px] p-7">
          <h2 className="text-2xl font-semibold tracking-tight text-white">
            Documentation &amp; Local Stack
          </h2>
          <div className="mt-6 grid gap-4 text-xs md:grid-cols-2">
            <div className="rounded-2xl border border-white/10 bg-black/50 p-4">
              <div className="font-semibold text-white">Hybrid ASR Pipeline</div>
              <p className="mt-1.5 leading-relaxed text-zinc-400">
                16 kHz mono 30 ms PCM frames stream into Moonshine Small Streaming (MIT) for live
                preview, with whisper.cpp base.en-q5_1 (MIT) refining multi-sentence utterances on CPU.
              </p>
            </div>
            <div className="rounded-2xl border border-white/10 bg-black/50 p-4">
              <div className="font-semibold text-white">Privacy &amp; Text Insertion</div>
              <p className="mt-1.5 leading-relaxed text-zinc-400">
                Audio stays in memory on your laptop. Finalized text is inserted via Win32 SendInput
                Unicode without stealing focus or uploading transcripts.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Pricing */}
      <section id="pricing" className="mx-auto max-w-5xl px-6 pb-24 pt-10">
        <div className="liquid-glass mx-auto max-w-lg rounded-[26px] p-8 text-center">
          <div className="font-mono text-[11px] uppercase tracking-widest text-zinc-400">
            Pricing
          </div>
          <div className="mt-3 text-5xl font-semibold tracking-tight text-white">₹0</div>
          <div className="mt-1 text-xs text-zinc-400">Forever · No subscriptions · No API keys</div>
          <ul className="mt-6 space-y-2 text-xs text-zinc-300">
            <li>✓ Unlimited local voice dictation</li>
            <li>✓ Right Alt push-to-talk &amp; “Type” wake word</li>
            <li>✓ 47+ allowlisted Windows voice commands</li>
            <li>✓ 100% offline after initial setup</li>
          </ul>
          <div className="mt-7 flex flex-col gap-2.5">
            <a
              href="https://orvix-voice.web.app/downloads/ORVIX-Setup-0.1.0-win.zip"
              download="ORVIX-Setup-0.1.0-win.zip"
              className="inline-block w-full rounded-full bg-white py-3 text-xs font-semibold text-black transition hover:bg-zinc-200"
            >
              Download for Windows (.zip)
            </a>
            <a
              href="https://github.com/Syxd09/Orvix/releases/latest/download/ORVIX-0.1.0-arm64.dmg"
              download="ORVIX-0.1.0-arm64.dmg"
              className="inline-block w-full rounded-full border border-white/20 bg-white/[0.06] py-3 text-xs font-semibold text-white transition hover:bg-white/[0.12]"
            >
              Download for Mac (Apple Silicon .dmg)
            </a>
            <a
              href="https://github.com/Syxd09/Orvix/releases/latest/download/ORVIX-0.1.0-x64.dmg"
              download="ORVIX-0.1.0-x64.dmg"
              className="inline-block w-full rounded-full border border-white/15 bg-white/[0.03] py-2.5 text-xs font-medium text-zinc-200 transition hover:bg-white/[0.1]"
            >
              Download for Mac (Intel .dmg)
            </a>
          </div>
        </div>
      </section>
    </div>
  );
}
