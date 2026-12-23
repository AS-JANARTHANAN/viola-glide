//! viola-agent: a Windows computer-use agent that reads the UI Automation tree before it looks at pixels.
//!
//! - [`gates`]: safety rules enforced in code (off-limits apps, hidden private windows, no passwords,
//!   no payments, yes-before-risky-actions).
//! - [`screen`]: the window as numbered text lines, and `compact` to keep prompts small.
//! - [`action`]: the JSON actions a model may ask for.
//! - [`agent`]: the step loop (read, decide, check, act, verify by reading again).
//! - [`llm`]: any OpenAI-compatible endpoint: Ollama locally, or Groq / Gemini / OpenAI / OpenRouter.
//! - `reader` / `win` (Windows only): UI Automation reading and actions, Win32 window handling.

pub mod action;
pub mod agent;
pub mod brain;
pub mod doctor;
pub mod gates;
pub mod instant;
pub mod linux;
pub mod llm;
#[cfg(windows)]
pub mod local;
pub mod long;
pub mod report;
pub mod rows;
pub mod screen;
pub mod stop;
pub mod vee;

#[cfg(windows)]
pub mod eyes;
#[cfg(windows)]
pub mod hooks;
#[cfg(windows)]
pub mod overlay;
#[cfg(windows)]
pub mod reader;
#[cfg(windows)]
pub mod win;
