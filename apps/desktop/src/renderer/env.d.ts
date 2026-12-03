/// <reference types="vite/client" />
import type { OrvixDesktopApi } from "../preload/index";

declare global {
  interface Window {
    orvix: OrvixDesktopApi;
  }
}

export {};
