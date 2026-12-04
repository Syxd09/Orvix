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

let lastPillW = 240;
let lastPillH = 56;

function stripPillCaption(): void {
  if (process.platform !== "win32" || !pillWindow || pillWindow.isDestroyed()) return;
  const buf = pillWindow.getNativeWindowHandle();
  if (buf.length >= 8) {
    bridge.send({ type: "strip_pill_caption", hwnd: buf.readBigUInt64LE(0).toString() });
  }
}

function setPillBounds(width: number, height: number): void {
  if (!pillWindow || pillWindow.isDestroyed() || (width === lastPillW && height === lastPillH)) return;
  lastPillW = width;
  lastPillH = height;
  const cur = pillWindow.getBounds();
  const display = screen.getDisplayMatching(cur);
  const centerX = cur.x + Math.round(cur.width / 2);
  const bottomY = cur.y + cur.height;
  const x = Math.max(
    display.workArea.x,
    Math.min(centerX - Math.round(width / 2), display.workArea.x + display.workArea.width - width),
  );
  const y = Math.max(
    display.workArea.y,
    Math.min(bottomY - height, display.workArea.y + display.workArea.height - height),
  );
  pillWindow.setBounds({ x, y, width, height });
  stripPillCaption();
}

function createPillWindow(): void {
  const display = screen.getPrimaryDisplay();
  const width = 240;
  const height = 56;
  lastPillW = width;
  lastPillH = height;
  const x = Math.round(display.workArea.x + (display.workArea.width - width) / 2);
  const y = Math.round(display.workArea.y + display.workArea.height - height - 20);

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
  pillWindow.once("ready-to-show", stripPillCaption);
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
    lastPillW = 240;
    lastPillH = 56;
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
      setPillBounds(320, 62);
    } else if (ev.state === "Finalizing" || ev.state === "Inserting") {
      setPillBounds(260, 56);
    } else if (ev.state === "Idle" || ev.state === "WakeListening") {
      setPillBounds(240, 56);
    }
  } else if (ev.type === "transcript_update" && !ev.segment.isFinal) {
    const len = ev.segment.text.length;
    if (len > 140) {
      setPillBounds(580, 152);
    } else if (len > 40) {
      setPillBounds(560, 118);
    } else if (len > 0) {
      setPillBounds(460, 76);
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
