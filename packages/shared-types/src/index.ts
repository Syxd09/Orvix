export type OrvixState =
  | "Idle"
  | "WakeListening"
  | "PushListening"
  | "Dictating"
  | "Finalizing"
  | "Inserting"
  | "Error";

export type ActivationMode = "push_to_talk" | "hands_free" | "both";

export interface AudioDeviceInfo {
  id: string;
  name: string;
  isDefault: boolean;
  sampleRateHz: number;
}

export interface DictionaryEntry {
  id: string;
  spoken: string;
  replacement: string;
}

export interface HistoryRecord {
  id: string;
  timestampIso: string;
  mode: "push_to_talk" | "hands_free";
  text: string;
  durationMs: number;
  engine: string;
}

export interface OrvixSettings {
  activationMode: ActivationMode;
  wakePhrase: string;
  pushToTalkKey: string;
  silenceEndpointMs: number;
  selectedMicId: string | null;
  micDisabled: boolean;
  language: string;
  pillExpanded: boolean;
  launchAtStartup: boolean;
}

export const DEFAULT_ORVIX_SETTINGS: OrvixSettings = {
  activationMode: "both",
  wakePhrase: "Type",
  pushToTalkKey: "RightAlt",
  silenceEndpointMs: 1200,
  selectedMicId: null,
  micDisabled: false,
  language: "en",
  pillExpanded: true,
  launchAtStartup: false,
};
