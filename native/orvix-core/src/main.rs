mod audio;
mod commands;
mod insertion;
mod ipc;
mod recognition;
mod state;
mod vad;
mod wakeword;

use std::io::{self, BufRead, Write};
use ipc::{CoreCommand, CoreEvent};
use state::{OrvixState, StateMachine};

fn emit(event: &CoreEvent) {
    if let Ok(line) = serde_json::to_string(event) {
        let mut out = io::stdout().lock();
        let _ = writeln!(out, "{line}");
        let _ = out.flush();
    }
}

fn main() {
    let mut sm = StateMachine::new();
    emit(&CoreEvent::StateChanged {
        state: sm.current(),
        reason: Some("core_initialized".into()),
    });

    let stdin = io::stdin();
    for line in stdin.lock().lines().map_while(Result::ok) {
        if line.trim().is_empty() {
            continue;
        }
        match serde_json::from_str::<CoreCommand>(&line) {
            Ok(CoreCommand::Ping) => emit(&CoreEvent::Pong {
                version: env!("CARGO_PKG_VERSION").into(),
            }),
            Ok(CoreCommand::GetStatus) => emit(&CoreEvent::StateChanged {
                state: sm.current(),
                reason: None,
            }),
            Ok(CoreCommand::SetMicDisabled { disabled }) => {
                let s = sm.set_mic_disabled(disabled);
                emit(&CoreEvent::StateChanged {
                    state: s,
                    reason: Some("mic_privacy_toggled".into()),
                });
            }
            Ok(CoreCommand::StartPushToTalk) => match sm.transition(OrvixState::PushListening) {
                Ok(s) => emit(&CoreEvent::StateChanged { state: s, reason: None }),
                Err(e) => emit(&CoreEvent::Error { code: "STATE_ERR".into(), message: e.into() }),
            },
            Ok(CoreCommand::StopPushToTalk) => match sm.transition(OrvixState::Finalizing) {
                Ok(s) => {
                    emit(&CoreEvent::StateChanged { state: s, reason: None });
                    let _ = sm.transition(OrvixState::Idle);
                    emit(&CoreEvent::StateChanged { state: sm.current(), reason: None });
                }
                Err(e) => emit(&CoreEvent::Error { code: "STATE_ERR".into(), message: e.into() }),
            },
            Ok(CoreCommand::CancelSession) => {
                let _ = sm.transition(OrvixState::Idle);
                emit(&CoreEvent::StateChanged {
                    state: sm.current(),
                    reason: Some("cancelled".into()),
                });
            }
            Ok(CoreCommand::ListAudioDevices) => {
                emit(&CoreEvent::StateChanged {
                    state: sm.current(),
                    reason: Some("audio_devices_stub".into()),
                });
            }
            Err(e) => emit(&CoreEvent::Error {
                code: "IPC_PARSE_ERR".into(),
                message: e.to_string(),
            }),
        }
    }
}
