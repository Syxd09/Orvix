import { app, BrowserWindow, ipcMain, Menu, screen, systemPreferences, type IpcMainInvokeEvent } from "electron";
import path from "node:path";
import type { CoreCommand, CoreEvent } from "@orvix/event-contracts";
import { CoreBridge, resolveCoreBinaryPath } from "./coreBridge";

let mainWindow: BrowserWindow | null = null;
let pillWindow: BrowserWindow | null = null;
const bridge = new CoreBridge(resolveCoreBinaryPath());

const ALLOWED_RENDERER_COMMANDS = new Set<CoreCommand["type"]>([
  "ping",
  "get_status",
  "set_mic_disabled",
  "update_settings",
  "start_push_to_talk",
  "stop_push_to_talk",
  "cancel_session",
  "list_audio_devices",
  "enroll_wake_word",
  "calibrate_phrase",
  "sync_dictionary",
]);

function isAllowedDevUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return (
      (parsed.protocol === "http:" || parsed.protocol === "https:") &&
      (parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1")
    );
  } catch {
    return false;
  }
}

function rendererUrl(hash = ""): string {
  const devUrl = !app.isPackaged ? process.env.VITE_DEV_SERVER_URL : undefined;
  if (devUrl && isAllowedDevUrl(devUrl)) {
    return hash ? `${devUrl}#${hash}` : devUrl;
  }
  const indexPath = path.resolve(__dirname, "../renderer/index.html");
  return hash ? `file://${indexPath}#${hash}` : `file://${indexPath}`;
}

function isTrustedSender(event: IpcMainInvokeEvent): boolean {
  const senderUrl = event.senderFrame?.url ?? "";
  if (!senderUrl) return false;
  if (senderUrl.startsWith("file://")) return true;
  const devUrl = !app.isPackaged ? process.env.VITE_DEV_SERVER_URL : undefined;
  return Boolean(devUrl && isAllowedDevUrl(devUrl) && senderUrl.startsWith(devUrl));
}

function attachSecurityGuards(win: BrowserWindow): void {
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event, targetUrl) => {
    const devUrl = !app.isPackaged ? process.env.VITE_DEV_SERVER_URL : undefined;
    const isOwnDev = Boolean(devUrl && isAllowedDevUrl(devUrl) && targetUrl.startsWith(devUrl));
    const isOwnFile = targetUrl.startsWith("file://");
    if (!isOwnDev && !isOwnFile) {
      event.preventDefault();
    }
  });
}

function createMainWindow(): void {
  const iconFile = process.platform === "win32" ? "../../build/icon.ico" : "../../build/icon.png";
  mainWindow = new BrowserWindow({
    width: 1080,
    height: 720,
    minWidth: 880,
    minHeight: 600,
    title: "ORVIX",
    icon: path.resolve(__dirname, iconFile),
    backgroundColor: "#070709",
    webPreferences: {
      preload: path.resolve(__dirname, "../preload/index.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  attachSecurityGuards(mainWindow);
  void mainWindow.loadURL(rendererUrl());
  mainWindow.on("closed", () => {
    mainWindow = null;
    if (pillWindow && !pillWindow.isDestroyed()) {
      pillWindow.close();
    }
  });
}

let lastPillW = 148;
let lastPillH = 34;
let lastPillBottomGap = 6;

function stripPillCaption(): void {
  if (process.platform !== "win32" || !pillWindow || pillWindow.isDestroyed()) return;
  const buf = pillWindow.getNativeWindowHandle();
  if (buf.length >= 8) {
    bridge.send({ type: "strip_pill_caption", hwnd: buf.readBigUInt64LE(0).toString() });
  }
}

function setPillBounds(width: number, height: number, bottomGap = 20): void {
  if (!pillWindow || pillWindow.isDestroyed()) return;
  if (width === lastPillW && height === lastPillH && bottomGap === lastPillBottomGap) return;
  lastPillW = width;
  lastPillH = height;
  lastPillBottomGap = bottomGap;
  const cur = pillWindow.getBounds();
  const display = screen.getDisplayMatching(cur);
  const centerX = cur.x + Math.round(cur.width / 2);
  const x = Math.max(
    display.workArea.x,
    Math.min(centerX - Math.round(width / 2), display.workArea.x + display.workArea.width - width),
  );
  const y = Math.max(
    display.workArea.y,
    display.workArea.y + display.workArea.height - height - bottomGap,
  );
  pillWindow.setBounds({ x, y, width, height });
  stripPillCaption();
}

function createPillWindow(): void {
  const display = screen.getPrimaryDisplay();
  const width = 148;
  const height = 34;
  lastPillW = width;
  lastPillH = height;
  lastPillBottomGap = 6;
  const x = Math.round(display.workArea.x + (display.workArea.width - width) / 2);
  const y = Math.round(display.workArea.y + display.workArea.height - height - 6);

  pillWindow = new BrowserWindow({
    width,
    height,
    x,
    y,
    title: "",
    frame: false,
    ...(process.platform === "win32" ? { thickFrame: false } : {}),
    transparent: true,
    roundedCorners: false,
    alwaysOnTop: true,
    focusable: false,
    minimizable: false,
    maximizable: false,
    skipTaskbar: true,
    resizable: false,
    hasShadow: false,
    webPreferences: {
      preload: path.resolve(__dirname, "../preload/index.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      backgroundThrottling: false,
    },
  });
  attachSecurityGuards(pillWindow);
  pillWindow.setMenuBarVisibility(false);
  pillWindow.setAlwaysOnTop(true, "screen-saver");
  if (process.platform === "darwin") {
    pillWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  }
  pillWindow.on("page-title-updated", (e) => e.preventDefault());
  pillWindow.once("ready-to-show", () => {
    stripPillCaption();
    setTimeout(stripPillCaption, 120);
    setTimeout(stripPillCaption, 500);
  });
  pillWindow.on("show", stripPillCaption);
  pillWindow.webContents.on("did-finish-load", () => {
    pillWindow?.setTitle("");
    stripPillCaption();
  });
  mainWindow?.on("minimize", stripPillCaption);
  mainWindow?.on("restore", stripPillCaption);
  void pillWindow.loadURL(rendererUrl("/pill"));
  pillWindow.on("closed", () => {
    pillWindow = null;
    lastPillW = 148;
    lastPillH = 34;
    lastPillBottomGap = 6;
  });
}

function broadcastEvent(ev: CoreEvent): void {
  if (ev.type === "exit_app") {
    bridge.stop();
    if (pillWindow && !pillWindow.isDestroyed()) pillWindow.destroy();
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.destroy();
    app.quit();
    return;
  }
  if (ev.type === "state_changed") {
    if (ev.state === "Dictating" || ev.state === "PushListening") {
      setPillBounds(224, 42, 20);
    } else if (ev.state === "Finalizing" || ev.state === "Inserting") {
      setPillBounds(176, 38, 20);
    } else if (ev.state === "Idle" || ev.state === "WakeListening") {
      setPillBounds(156, 36, 6);
    }
  } else if (ev.type === "transcript_update" && !ev.segment.isFinal) {
    const len = ev.segment.text.length;
    if (len > 100) {
      setPillBounds(420, 92, 20);
    } else if (len > 35) {
      setPillBounds(368, 70, 20);
    } else if (len > 0) {
      setPillBounds(296, 42, 20);
    }
  }
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("orvix:core-event", ev);
  }
  if (pillWindow && !pillWindow.isDestroyed()) {
    pillWindow.webContents.send("orvix:core-event", ev);
  }
}

app.whenReady().then(() => {
  if (process.platform === "win32") {
    app.setAppUserModelId("com.orvix.desktop");
  } else if (process.platform === "darwin") {
    void systemPreferences.askForMediaAccess("microphone").catch(() => {});
    if (!systemPreferences.isTrustedAccessibilityClient(false)) {
      systemPreferences.isTrustedAccessibilityClient(true);
    }
  }
  Menu.setApplicationMenu(null);
  bridge.onEvent(broadcastEvent);
  bridge.start();

  ipcMain.handle("orvix:send-command", (event, cmd: unknown) => {
    if (!isTrustedSender(event)) return;
    if (!cmd || typeof cmd !== "object" || Array.isArray(cmd)) return;
    const type = (cmd as { type?: unknown }).type;
    if (typeof type !== "string" || !ALLOWED_RENDERER_COMMANDS.has(type as CoreCommand["type"])) {
      return;
    }
    bridge.send(cmd as CoreCommand);
  });
  ipcMain.handle("orvix:get-snapshot", (event) => {
    if (!isTrustedSender(event)) {
      return { state: "Idle", settings: bridge.getSettings() };
    }
    return {
      state: bridge.getState(),
      settings: bridge.getSettings(),
    };
  });
  ipcMain.handle("orvix:toggle-pill", (event, visible: unknown) => {
    if (!isTrustedSender(event) || typeof visible !== "boolean") return;
    if (!pillWindow || pillWindow.isDestroyed()) return;
    if (visible) pillWindow.showInactive();
    else pillWindow.hide();
  });

  createMainWindow();
  createPillWindow();

  app.on("activate", () => {
    bridge.start();
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
      createPillWindow();
    }
  });
});

app.on("before-quit", () => {
  bridge.stop();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    bridge.stop();
    app.quit();
  }
});
