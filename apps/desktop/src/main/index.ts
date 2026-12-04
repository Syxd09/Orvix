import { app, BrowserWindow, ipcMain, Menu, screen } from "electron";
import path from "node:path";
import type { CoreCommand, CoreEvent } from "@orvix/event-contracts";
import { CoreBridge, resolveCoreBinaryPath } from "./coreBridge";

let mainWindow: BrowserWindow | null = null;
let pillWindow: BrowserWindow | null = null;
const bridge = new CoreBridge(resolveCoreBinaryPath());

function rendererUrl(hash = ""): string {
  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    return hash ? `${devUrl}#${hash}` : devUrl;
  }
  const indexPath = path.resolve(__dirname, "../renderer/index.html");
  return hash ? `file://${indexPath}#${hash}` : `file://${indexPath}`;
}

function createMainWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1080,
    height: 720,
    minWidth: 880,
    minHeight: 600,
    title: "ORVIX",
    icon: path.resolve(__dirname, "../../build/icon.ico"),
    backgroundColor: "#070709",
    webPreferences: {
      preload: path.resolve(__dirname, "../preload/index.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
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

function setPillBounds(width: number, height: number): void {
  if (!pillWindow || (width === lastPillW && height === lastPillH)) return;
  lastPillW = width;
  lastPillH = height;
  const display = screen.getPrimaryDisplay();
  const x = Math.round(display.workArea.x + (display.workArea.width - width) / 2);
  const y = Math.round(display.workArea.y + display.workArea.height - height - 20);
  pillWindow.setBounds({ x, y, width, height });
}

function createPillWindow(): void {
  const display = screen.getPrimaryDisplay();
  const width = 240;
  const height = 56;
  const x = Math.round(display.workArea.x + (display.workArea.width - width) / 2);
  const y = Math.round(display.workArea.y + display.workArea.height - height - 20);

  pillWindow = new BrowserWindow({
    width,
    height,
    x,
    y,
    title: "",
    frame: false,
    thickFrame: false,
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
      backgroundThrottling: false,
    },
  });
  pillWindow.setMenuBarVisibility(false);
  pillWindow.setAlwaysOnTop(true, "screen-saver");
  const stripCaption = () => {
    if (process.platform !== "win32" || !pillWindow || pillWindow.isDestroyed()) return;
    const buf = pillWindow.getNativeWindowHandle();
    if (buf.length >= 8) {
      bridge.send({ type: "strip_pill_caption", hwnd: buf.readBigUInt64LE(0).toString() });
    }
  };
  pillWindow.once("ready-to-show", stripCaption);
  mainWindow?.on("minimize", stripCaption);
  void pillWindow.loadURL(rendererUrl("/pill"));
  pillWindow.on("closed", () => {
    pillWindow = null;
  });
}

function broadcastEvent(ev: CoreEvent): void {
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
  mainWindow?.webContents.send("orvix:core-event", ev);
  pillWindow?.webContents.send("orvix:core-event", ev);
}

app.whenReady().then(() => {
  if (process.platform === "win32") {
    app.setAppUserModelId("com.orvix.desktop");
  }
  Menu.setApplicationMenu(null);
  bridge.onEvent(broadcastEvent);
  bridge.start();

  ipcMain.handle("orvix:send-command", (_e, cmd: CoreCommand) => {
    bridge.send(cmd);
  });
  ipcMain.handle("orvix:get-snapshot", () => ({
    state: bridge.getState(),
    settings: bridge.getSettings(),
  }));
  ipcMain.handle("orvix:toggle-pill", (_e, visible: boolean) => {
    if (!pillWindow) return;
    if (visible) pillWindow.showInactive();
    else pillWindow.hide();
  });

  createMainWindow();
  createPillWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
      createPillWindow();
    }
  });
});

app.on("window-all-closed", () => {
  bridge.stop();
  if (process.platform !== "darwin") {
    app.quit();
  }
});
