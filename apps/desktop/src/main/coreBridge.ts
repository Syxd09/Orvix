import { ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import { app } from "electron";
import fs from "node:fs";
import path from "node:path";
import type { CoreCommand, CoreEvent } from "@orvix/event-contracts";
import { DEFAULT_ORVIX_SETTINGS, type OrvixSettings, type OrvixState } from "@orvix/shared-types";

export class CoreBridge {
  private child: ChildProcessWithoutNullStreams | null = null;
  private state: OrvixState = "Idle";
  private settings: OrvixSettings = { ...DEFAULT_ORVIX_SETTINGS };
  private listeners = new Set<(ev: CoreEvent) => void>();
  private buffer = "";

  constructor(private readonly coreBinaryPath: string) {}

  start(): void {
    if (this.child && !this.child.killed) {
      return;
    }
    const repoRoot = path.resolve(__dirname, "../../../..");
    const packagedWorkerDir = path.join(process.resourcesPath ?? "", "worker");
    const isWin = process.platform === "win32";
    const devPyExe = isWin
      ? path.join(repoRoot, ".venv", "Scripts", "python.exe")
      : path.join(repoRoot, ".venv", "bin", "python3");
    const fallbackVenvPy = isWin ? "D:\\Orviz\\.venv\\Scripts\\python.exe" : "";
    const pyExe = fs.existsSync(devPyExe)
      ? devPyExe
      : fallbackVenvPy && fs.existsSync(fallbackVenvPy)
        ? fallbackVenvPy
        : isWin
          ? "python"
          : "python3";

    const devWorker = path.join(repoRoot, "native", "orvix-core", "python_worker.py");
    const pkgWorker = path.join(packagedWorkerDir, "python_worker.py");
    const workerScript = fs.existsSync(devWorker) ? devWorker : pkgWorker;

    const useRustCore = process.env.ORVIX_USE_RUST_CORE === "1";
    const spawnTarget: [string, string[]] | null =
      useRustCore && fs.existsSync(this.coreBinaryPath)
        ? [this.coreBinaryPath, []]
        : fs.existsSync(workerScript)
          ? [pyExe, [workerScript]]
          : null;

    if (spawnTarget) {
      const defaultModels = isWin ? "D:\\Orviz\\models" : path.join(repoRoot, "models");
      const env = {
        ...process.env,
        ORVIX_MAIN_PID: String(process.pid),
        ORVIX_USER_DATA_DIR: app.getPath("userData"),
        ORVIX_BENCHMARK_DIR: fs.existsSync(pkgWorker) ? packagedWorkerDir : path.join(repoRoot, "tests", "performance"),
        ORVIX_MODELS_DIR: fs.existsSync(path.join(repoRoot, "models")) ? path.join(repoRoot, "models") : defaultModels,
      };
      this.child = spawn(spawnTarget[0], spawnTarget[1], { stdio: ["pipe", "pipe", "pipe"], env });
      this.child.stdout.on("data", (chunk: Buffer) => {
        this.buffer += chunk.toString("utf8");
        const lines = this.buffer.split(/\r?\n/);
        this.buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          try {
            const ev = JSON.parse(line) as CoreEvent;
            if (ev.type === "state_changed") {
              this.state = ev.state;
            }
            this.emit(ev);
          } catch (err) {
            console.warn("[coreBridge] Failed to parse worker stdout line:", err);
          }
        }
      });
      this.child.stderr.on("data", (chunk: Buffer) => {
        const msg = chunk.toString("utf8").trim();
        if (msg) {
          console.error("[orvix-core stderr]", msg.slice(0, 500));
        }
      });
      this.child.on("exit", () => {
        this.child = null;
      });
      this.send({ type: "ping" });
      return;
    }

    // Fallback TypeScript state machine until orvix-core.exe is compiled with Cargo.
    this.emit({
      type: "state_changed",
      state: this.state,
      reason: "ts_foundation_bridge",
    });
  }

  onEvent(cb: (ev: CoreEvent) => void): () => void {
    this.listeners.add(cb);
    return () => this.listeners.delete(cb);
  }

  getSettings(): OrvixSettings {
    return { ...this.settings };
  }

  getState(): OrvixState {
    return this.state;
  }

  send(cmd: CoreCommand): void {
    if (this.child && !this.child.killed) {
      this.child.stdin.write(`${JSON.stringify(cmd)}\n`);
      return;
    }

    // Foundation fallback handling
    switch (cmd.type) {
      case "ping":
        this.emit({ type: "pong", version: "0.1.0-ts-bridge" });
        break;
      case "get_status":
        this.emit({ type: "state_changed", state: this.state });
        break;
      case "set_mic_disabled":
        this.settings.micDisabled = cmd.disabled;
        this.state = cmd.disabled
          ? "Idle"
          : this.settings.activationMode !== "push_to_talk"
            ? "WakeListening"
            : "Idle";
        this.emit({
          type: "state_changed",
          state: this.state,
          reason: cmd.disabled ? "mic_disabled" : "mic_enabled",
        });
        break;
      case "update_settings":
        this.settings = { ...this.settings, ...cmd.settings };
        break;
      case "start_push_to_talk":
        if (this.settings.micDisabled) {
          this.emit({
            type: "error",
            code: "MIC_DISABLED",
            message: "Microphone is disabled by privacy control.",
          });
          return;
        }
        this.state = "Dictating";
        this.emit({ type: "state_changed", state: this.state });
        this.emit({
          type: "transcript_update",
          segment: {
            text: "Listening via Phase 1 foundation bridge...",
            isStable: false,
            isFinal: false,
            engine: "foundation-stub",
            timestampMs: Date.now(),
          },
        });
        break;
      case "stop_push_to_talk":
        this.state = "Finalizing";
        this.emit({ type: "state_changed", state: this.state });
        this.state =
          this.settings.activationMode !== "push_to_talk" && !this.settings.micDisabled
            ? "WakeListening"
            : "Idle";
        this.emit({ type: "state_changed", state: this.state });
        break;
      case "cancel_session":
        this.state = "Idle";
        this.emit({ type: "state_changed", state: this.state, reason: "cancelled" });
        break;
      case "list_audio_devices":
        this.emit({
          type: "audio_devices",
          devices: [
            { id: "default", name: "System Default Microphone", isDefault: true, sampleRateHz: 16000 },
          ],
        });
        break;
    }
  }

  stop(): void {
    const proc = this.child;
    this.child = null;
    if (!proc || proc.killed) return;
    try {
      proc.stdin.end();
    } catch {
      // Ignore if stdin already closed
    }
    const timer = setTimeout(() => {
      if (!proc.killed) {
        try {
          proc.kill();
        } catch {
          // Ignore if process already exited
        }
      }
    }, 500);
    proc.once("exit", () => clearTimeout(timer));
  }

  private emit(ev: CoreEvent): void {
    for (const cb of this.listeners) {
      cb(ev);
    }
  }
}

export function resolveCoreBinaryPath(): string {
  const binName = process.platform === "win32" ? "orvix-core.exe" : "orvix-core";
  return path.resolve(__dirname, `../../../../native/orvix-core/target/release/${binName}`);
}
