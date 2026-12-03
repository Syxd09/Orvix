use serde::{Deserialize, Serialize};
use crate::state::OrvixState;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TranscriptSegment {
    pub text: String,
    pub is_stable: bool,
    pub is_final: bool,
    pub engine: String,
    pub timestamp_ms: u64,
}

#[derive(Debug, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum CoreCommand {
    Ping,
    GetStatus,
    SetMicDisabled { disabled: bool },
    StartPushToTalk,
    StopPushToTalk,
    CancelSession,
    ListAudioDevices,
}

#[derive(Debug, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum CoreEvent {
    Pong { version: String },
    StateChanged { state: OrvixState, reason: Option<String> },
    Error { code: String, message: String },
}
