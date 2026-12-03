/// Interchangeable speech recognition trait (ORVIX Spec §9).
pub trait SpeechRecognizer: Send {
    fn engine_name(&self) -> &'static str;
    fn start_session(&mut self) -> Result<(), String>;
    fn feed_pcm_f32(&mut self, samples: &[f32]) -> Result<Option<String>, String>;
    fn finish_session(&mut self) -> Result<String, String>;
}
