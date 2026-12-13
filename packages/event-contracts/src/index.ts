import type {
  AudioDeviceInfo,
  OrvixSettings,
  OrvixState,
} from "@orvix/shared-types";

export interface TranscriptSegment {
  text: string;
  isStable: boolean;
  isFinal: boolean;
  engine: string;
  timestampMs: number;
}

export type CoreCommand =
  | { type: "ping" }
  | { type: "get_status" }
  | { type: "update_settings"; settings: Partial<OrvixSettings> }
  | { type: "set_mic_disabled"; disabled: boolean }
  | { type: "start_push_to_talk" }
  | { type: "stop_push_to_talk" }
  | { type: "cancel_session" }
  | { type: "list_audio_devices" }
  | { type: "enroll_wake_word" }
  | { type: "calibrate_phrase"; phrase: string }
  | { type: "sync_dictionary"; entries: Array<{ spoken: string; replacement: string }> }
  | { type: "strip_pill_caption"; hwnd: string };

export type CoreEvent =
  | { type: "pong"; version: string }
  | { type: "state_changed"; state: OrvixState; reason?: string }
  | { type: "audio_level"; rms: number }
  | { type: "transcript_update"; segment: TranscriptSegment }
  | { type: "text_inserted"; text: string; targetApp?: string }
  | { type: "audio_devices"; devices: AudioDeviceInfo[] }
  | { type: "wake_enrolled"; sampleCount: number }
  | { type: "calibration_result"; phrase: string; heard: string; ok: boolean }
  | { type: "wake_debug"; heard: string; similarity: number }
  | { type: "adaptive_stats"; wakeSamples: number; vocabCount: number; sessionsLearned: number }
  | { type: "exit_app"; reason?: string }
  | { type: "error"; code: string; message: string };
