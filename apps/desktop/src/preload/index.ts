import { contextBridge, ipcRenderer } from "electron";
import type { CoreCommand, CoreEvent } from "@orvix/event-contracts";
import type { OrvixSettings, OrvixState } from "@orvix/shared-types";

export interface OrvixDesktopApi {
  sendCommand: (cmd: CoreCommand) => Promise<void>;
  getSnapshot: () => Promise<{ state: OrvixState; settings: OrvixSettings }>;
  togglePill: (visible: boolean) => Promise<void>;
  onCoreEvent: (callback: (ev: CoreEvent) => void) => () => void;
}

const api: OrvixDesktopApi = {
  sendCommand: (cmd) => ipcRenderer.invoke("orvix:send-command", cmd),
  getSnapshot: () => ipcRenderer.invoke("orvix:get-snapshot"),
  togglePill: (visible) => ipcRenderer.invoke("orvix:toggle-pill", visible),
  onCoreEvent: (callback) => {
    const handler = (_event: Electron.IpcRendererEvent, payload: CoreEvent) => {
      callback(payload);
    };
    ipcRenderer.on("orvix:core-event", handler);
    return () => ipcRenderer.removeListener("orvix:core-event", handler);
  },
};

contextBridge.exposeInMainWorld("orvix", api);
