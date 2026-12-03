use serde::{Deserialize, Serialize};

/// Authoritative application state machine (ORVIX Spec §5).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum OrvixState {
    Idle,
    WakeListening,
    PushListening,
    Dictating,
    Finalizing,
    Inserting,
    Error,
}

#[derive(Debug, Clone)]
pub struct StateMachine {
    current: OrvixState,
    hands_free_enabled: bool,
    mic_disabled: bool,
}

impl StateMachine {
    pub fn new() -> Self {
        Self {
            current: OrvixState::Idle,
            hands_free_enabled: false,
            mic_disabled: false,
        }
    }

    pub fn current(&self) -> OrvixState {
        self.current
    }

    pub fn transition(&mut self, next: OrvixState) -> Result<OrvixState, &'static str> {
        if self.mic_disabled && matches!(next, OrvixState::WakeListening | OrvixState::PushListening | OrvixState::Dictating) {
            return Err("Microphone is disabled by privacy control");
        }
        // Safeguard: only one dictation session may be active.
        if self.current == OrvixState::Dictating && matches!(next, OrvixState::PushListening | OrvixState::WakeListening) {
            return Err("Cannot start a new listening session while Dictating");
        }
        self.current = next;
        Ok(self.current)
    }

    pub fn set_hands_free(&mut self, enabled: bool) -> OrvixState {
        self.hands_free_enabled = enabled;
        if self.current == OrvixState::Idle && enabled && !self.mic_disabled {
            self.current = OrvixState::WakeListening;
        } else if self.current == OrvixState::WakeListening && !enabled {
            self.current = OrvixState::Idle;
        }
        self.current
    }

    pub fn set_mic_disabled(&mut self, disabled: bool) -> OrvixState {
        self.mic_disabled = disabled;
        if disabled {
            self.current = OrvixState::Idle;
        } else if self.hands_free_enabled {
            self.current = OrvixState::WakeListening;
        }
        self.current
    }
}
