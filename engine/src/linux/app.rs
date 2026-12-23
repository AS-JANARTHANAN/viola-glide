//! The commands of `viola` on Linux, for any [`Machine`]: what to show, what to do, and how a task is run. The
//! terminal and the real computer are joined to it in `cli.rs`.

use serde_json::Value;

use super::desktop::{LinuxDesktop, Machine};
use super::guard::{Attended, Guarded};
use super::watch::Watch;
use super::windows;
use crate::action::{Action, WindowOp};
use crate::agent::{self, Desktop, Outcome, Planner, User};
use crate::brain::{self, Route};
use crate::{instant, long, rows};

pub const HELP: &str = "\
viola - an agent that does tasks in your own apps (Linux, experimental)

USAGE:
    viola <command> [options]

COMMANDS:
    run \"<goal>\"      Do a task, one checked step at a time (Esc twice stops it)
    read              Print the window being worked in, as the model sees it
    windows           List open windows and whether the agent may use them
    act '<json>'      Do one action on a fresh read, e.g. viola act '{\"action\":\"tap\",\"n\":3}'
                      (or name the element: {\"action\":\"tap\",\"name\":\"Save\"})
    shot <file.jpg>   Save a picture of that window; whatever covers it is black
    report <log>      Turn a run's log (runs/*.jsonl) into an HTML receipt
    doctor            Check what Viola needs on this computer
    version           Print the version

OPTIONS (run):
    --provider <p>    ollama | groq | gemini | openai | openrouter | custom   (env VIOLA_PROVIDER)
    --model <m>       model name for that provider                          (env VIOLA_MODEL)
    --max-steps <n>   default 30
    --trace <file>    write every prompt and reply to <file>
    --long            a long task in small checked parts (limits: --max-minutes 90, --max-calls 1500)
    --rows <file.csv> do the goal once per row of a CSV file
    --resume <file>   continue a --long or --rows run from its log; \"last\" = the newest log
    --background      don't bring the window to the front unless a step needs it
    --real-mouse      click with your mouse pointer instead of asking the app to press

OPTIONS (read, act, run, shot):
    --in <app>        work in this app's window, e.g. --in firefox

OPTIONS (act):
    --yes             you approve this one risky action yourself

Model keys come from GROQ_API_KEY, GEMINI_API_KEY, OPENAI_API_KEY or OPENROUTER_API_KEY.
Needs an X11 (Xorg) session; Wayland isn't supported yet. See docs/linux.md.";

/// The desktop with its guard.
pub type Mine<M> = Guarded<LinuxDesktop<M>>;

/// After the user touches the keyboard or mouse, Viola waits until they have been still for this long.
const QUIET: std::time::Duration = std::time::Duration::from_secs(3);

pub fn desktop<M: Machine>(machine: M, watch: Watch, app: Option<&str>) -> Result<Mine<M>, String> {
    let mut inner = LinuxDesktop::new(machine, watch.clone());
    if let Some(app) = app {
        inner.pin(app)?;
    }
    Ok(Guarded { inner, watch, quiet: QUIET })
}

pub fn list<M: Machine>(machine: &mut M) -> String {
    let all = machine.windows();
    let lines: Vec<String> = windows::places(&all).into_iter().map(windows::listed).collect();
    if lines.is_empty() {
        return "No open windows were found.".into();
    }
    lines.join("\n")
}

/// Does one action given as JSON on a fresh read, and gives back the screen after it.
pub fn act<M: Machine>(d: &mut Mine<M>, json: &str, approved: bool) -> Result<String, String> {
    let mut value: Value = serde_json::from_str(json).map_err(|e| format!("bad JSON: {e}"))?;
    let screen = d.read();
    let place = d.inner.target_name();
    if value.get("n").is_none() {
        if let Some(name) = value.get("name").and_then(Value::as_str) {
            let found = screen.elements.iter().find(|e| e.name.eq_ignore_ascii_case(name));
            let n = found.ok_or_else(|| format!("no element named \"{name}\" in {place}"))?.n;
            value["n"] = serde_json::json!(n);
        }
    }
    let action = Action::from_json(&value).map_err(|e| format!("bad action: {e}"))?;
    d.perform(&action, approved)?;
    Ok(format!("ok: {} in {place}\n\n{}", action.describe(), d.read().text()))
}

/// Simple commands that need no model. None: it is a task.
pub fn simple<M: Machine>(d: &mut Mine<M>, goal: &str, check: impl FnOnce() -> String) -> Option<Result<String, String>> {
    let later = |what: &str| Some(Err(format!("{what} isn't available on Linux yet.")));
    let action = match brain::route(goal) {
        Route::Task => return None,
        Route::Check => return Some(Ok(check())),
        Route::Launch(_) => instant::instant(goal, "")?,
        Route::Web(url) => Action::OpenUrl { url },
        Route::Switch(_) => {
            let app = brain::normalize(goal).to_lowercase().trim_start_matches("switch to ").trim().to_string();
            Action::Window { what: WindowOp::Front, app }
        }
        Route::Media(_) => return later("Changing the volume or the track"),
        Route::Tile(..) => return later("Putting windows side by side"),
        Route::Project(_) => return later("Opening a project"),
        Route::Recall => return later("Going back to the previous window"),
    };
    Some(d.perform(&action, false).map(|()| format!("Done: {}", action.describe())))
}

/// How a task is worked through.
pub enum Way {
    Steps(agent::Options),
    Long(long::LongOptions),
    Rows(rows::Table, rows::RowsOptions),
}

pub fn run<M: Machine, U: User>(d: &mut Mine<M>, goal: &str, planner: &mut dyn Planner, user: U, way: Way) -> Outcome {
    let mut user = Attended { inner: user, watch: d.watch.clone() };
    if !d.watch.is_alive() {
        return Outcome::Failed("Your keys can't be watched, so Esc twice wouldn't stop this. Nothing was done.".into());
    }
    let outcome = match way {
        Way::Steps(o) => agent::run(goal, d, planner, &mut user, &o),
        Way::Long(o) => long::run(goal, d, planner, &mut user, &o),
        Way::Rows(table, o) => rows::run(goal, &table, d, planner, &mut user, &o),
    };
    match outcome {
        // The last step may have failed because of the stop.
        Outcome::Failed(_) if d.watch.stop_requested() => Outcome::Stopped("Stopped by the user.".into()),
        o => o,
    }
}
