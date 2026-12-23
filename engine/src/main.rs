//! `viola` command line.

use std::io::{BufRead, IsTerminal, Write};
use std::process::ExitCode;

use viola_agent::agent::{self, Outcome, User};
use viola_agent::stop::StopSignal;

#[cfg(not(windows))]
const HELP: &str = viola_agent::linux::app::HELP;
#[cfg(windows)]
const HELP: &str = "\
viola - a Windows agent that reads the UI tree before pixels

USAGE:
    viola <command> [options]

COMMANDS:
    plan-step         Plan one text-only screen step for the optional call adapter (stdin JSON)\n    targets           List eligible desktop windows as JSON
    desk              Accept one desktop request on standard input
    run \"<goal>\"      Do a task, one checked step at a time (Esc twice stops it)
    read              Print the window being worked in, as the model sees it
    windows           List open windows and whether the agent may use them
    act '<json>'      Do one action on a fresh read, e.g. viola act '{\"action\":\"tap\",\"n\":3}'
                      (or name the element: {\"action\":\"tap\",\"name\":\"Save\"})
    report <log>      Turn a run's log (runs/*.jsonl) into an HTML receipt: every step with its proof on screen
    doctor            Check UI Automation and Ollama
    version           Print the version

OPTIONS (run):
    --provider <p>    ollama | groq | gemini | openai | openrouter | custom   (env VIOLA_PROVIDER)
    --model <m>       model name for that provider                          (env VIOLA_MODEL)
    --max-steps <n>   default 30
    --trace <file>    write every prompt and reply to <file>
    --long            a long task: a manager hands out small parts one at a time, each is checked
                      on screen and logged to runs/<id>.jsonl (limits: --max-minutes 90, --max-calls 1500)
    --resume <file>   continue a long task (or a --rows run) from its log; \"last\" = the newest log
    --rows <file.csv> do the goal once per row of a CSV file (header line first); the first column is the
                      row's key: a row counts only when the screen shows its key outside an input field,
                      and a row whose key already shows is skipped, so a restart never enters it twice
    --in <app>        work in this app's window (e.g. customer_entry), wherever it is
    --background      press buttons invisibly through UI Automation instead of taking over
                      the screen (default: take over: window in front, Viola's own cursor on screen
                      flies to each element; your mouse is left alone)
    --real-mouse      take over with your real mouse instead of Viola's own cursor
OPTIONS (act):
    --in <app>        act in this app's window (e.g. notepad), not the one in front
    --yes             you approve this one risky action yourself

Model keys come from GROQ_API_KEY, GEMINI_API_KEY, OPENAI_API_KEY or OPENROUTER_API_KEY.
Default is local Ollama. Cloud providers require explicit selection.";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let cmd = args.first().map(String::as_str).unwrap_or("");
    let rest = if args.is_empty() { &[][..] } else { &args[1..] };
    #[cfg(windows)]
    let _lock = if matches!(cmd, "act" | "run" | "desk") {
        match viola_agent::local::lock() {
            Ok(l) => Some(l),
            Err(e) => {
                eprintln!("{e}");
                return ExitCode::FAILURE;
            }
        }
    } else {
        None
    };
    #[cfg(windows)]
    match cmd {
        "targets" => {
            viola_agent::local::targets();
            return ExitCode::SUCCESS;
        }
        "desk" => return platform::desk(),
        #[cfg(windows)]
        "overlay" => return overlay_host(true, false),
        "core" => return overlay_host(!rest.iter().any(|a| a == "--no-bar"), true),
        _ => {}
    }
    match cmd {
        "plan-step" => plan_step(),
        "doctor" => {
            let report = viola_agent::doctor::run();
            print!("{report}");
            if report.all_required_ok() {
                ExitCode::SUCCESS
            } else {
                ExitCode::FAILURE
            }
        }
        "-V" | "--version" | "version" => {
            println!("viola {}", env!("CARGO_PKG_VERSION"));
            ExitCode::SUCCESS
        }
        "" | "-h" | "--help" | "help" => {
            println!("{HELP}");
            ExitCode::SUCCESS
        }
        "report" => {
            let Some(log) = positional(rest).first().copied() else {
                eprintln!(
                    "viola report needs a log file, e.g. viola report runs/rows-1797600000.jsonl"
                );
                return ExitCode::from(2);
            };
            match write_receipt(log) {
                Ok(out) => {
                    println!("Receipt: {out}");
                    ExitCode::SUCCESS
                }
                Err(e) => {
                    eprintln!("viola: {e}");
                    ExitCode::FAILURE
                }
            }
        }
        "read" | "windows" | "act" | "run" => platform::command(cmd, rest),
        #[cfg(not(windows))]
        "shot" => platform::command(cmd, rest),
        other => {
            eprintln!("viola: unknown command '{other}'\n\n{HELP}");
            ExitCode::from(2)
        }
    }
}

/// The call adapter supplies its device-specific action vocabulary. Transport is
/// stdin/stdout, no endpoint is opened. Device code still has final authority.
fn plan_step() -> ExitCode {
    use std::io::Read;
    use viola_agent::agent::Planner;
    use viola_agent::llm::{ChatPlanner, Provider};
    #[derive(serde::Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Turn {
        system: String,
        user: String,
    }
    let input = std::io::stdin().lock().take(65537);
    let Ok(turn) = serde_json::from_reader::<_, Turn>(input) else {
        eprintln!("Invalid step.");
        return ExitCode::from(2);
    };
    if turn.system.is_empty() || turn.user.is_empty() || turn.system.len() + turn.user.len() > 64000
    {
        return ExitCode::from(2);
    }
    let provider = match Provider::resolve(None, None) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("{e}");
            return ExitCode::FAILURE;
        }
    };
    match ChatPlanner::new(provider).decide(&turn.system, &turn.user) {
        Ok(v) if v["action"].is_string() => {
            println!("{v}");
            ExitCode::SUCCESS
        }
        _ => {
            eprintln!("No usable step. Check the configured model.");
            ExitCode::FAILURE
        }
    }
}

/// Writes `<log>.html` next to a run's log and returns its path.
fn write_receipt(log: &str) -> Result<String, String> {
    let text = std::fs::read_to_string(log).map_err(|e| format!("can't read {log}: {e}"))?;
    let out = std::path::Path::new(log).with_extension("html");
    let title = format!(
        "Viola receipt: {}",
        std::path::Path::new(log)
            .file_stem()
            .map(|s| s.to_string_lossy().into_owned())
            .unwrap_or_default()
    );
    std::fs::write(&out, viola_agent::report::html(&text, &title))
        .map_err(|e| format!("can't write {}: {e}", out.display()))?;
    Ok(out.display().to_string())
}

/// `--resume last`: the newest log in runs/ of the right kind (rows logs start with "rows-").
fn newest_log(rows: bool) -> Option<String> {
    std::fs::read_dir("runs")
        .ok()?
        .filter_map(Result::ok)
        .filter(|e| {
            let name = e.file_name().to_string_lossy().into_owned();
            name.ends_with(".jsonl") && name.starts_with("rows-") == rows
        })
        .max_by_key(|e| e.metadata().and_then(|m| m.modified()).ok())
        .map(|e| e.path().display().to_string())
}

/// Value after `--name` in the arguments.
fn flag<'a>(args: &'a [String], name: &str) -> Option<&'a str> {
    args.iter()
        .position(|a| a == name)
        .and_then(|i| args.get(i + 1))
        .map(String::as_str)
}

const SWITCHES: &[&str] = &[
    "--yes",
    "--long",
    "--background",
    "--takeover",
    "--real-mouse",
];

/// Arguments that are not flags or flag values.
fn positional(args: &[String]) -> Vec<&str> {
    let mut out = Vec::new();
    let mut skip = false;
    for a in args {
        if skip {
            skip = false;
            continue;
        }
        // Switches take no value; every other --flag is followed by its value.
        if SWITCHES.contains(&a.as_str()) {
            continue;
        }
        if a.starts_with("--") {
            skip = true;
            continue;
        }
        out.push(a.as_str());
    }
    out
}

/// The person at the terminal (and, while the agent has the screen, the takeover bar they see).
struct TerminalUser {
    stop: StopSignal,
    #[cfg(windows)]
    bar: Option<Bar>,
}

/// `viola overlay`: the takeover bar, live drawer and mascot for a takeover driven by another process
/// (Viola's laptop helper). Reads JSON lines on stdin:
///   {"type":"say","text":"..."}                      what she is doing now (mood and cue follow the text)
///   {"type":"board","goal":"..","steps":[..],"waiting":null,"tasks":[{"label","state","age","urgent"}]}
///   {"type":"point","x":..,"y":..} {"type":"tap"} {"type":"passthrough","on":true} {"type":"close"}
///   {"type":"guide","rect":[l,t,r,b]|null,"text":".."}  a box round what the user should press, in guide mode
///   {"type":"ask","id":..,"text":..,"choices":[..],"spots":[[l,t,r,b]|null],"rect":[l,t,r,b]}  a question with
///     answer buttons beside `rect` (no text and no choices: take question `id` away)
///   {"type":"mic","state":"off|deaf|ready|on|busy","level":0..1}  the microphone in the input box
///   {"type":"words","text":..}                        the words so far, while the user speaks
///   {"type":"heard","text":..,"send":true,"more":true}  what the user said, into the box (sent; and listening on)
///   {"type":"stopped","step":..,"why":..}             a refused step, as a card under the chips
/// Writes "stop" when Stop is pressed and "touch" while the user handles the bar, and
/// {"event":"answer","id":..,"i":..,"text":..} when he himself presses an answer button,
/// and {"event":"mic","do":"start|stop|cancel"} for the microphone.
/// `core` is the same process with the native eyes and the input hooks in it ({"op":...} lines, see `eyes`):
///   {"id":1,"op":"mark|diff|settle|shot|rest",...} answers {"id":1,...}; {"op":"cancel"} ends a waiting settle
/// It writes {"event":"him","what":".."} when the user himself clicks, types or scrolls (never which key), and
/// {"event":"esc"} for Esc twice.
#[cfg(windows)]
fn overlay_host(bar: bool, core: bool) -> ExitCode {
    use std::sync::{Arc, Mutex};
    use std::time::{Duration, Instant};
    use viola_agent::overlay::{Board, Overlay, TaskRow};
    use windows::Win32::UI::Input::KeyboardAndMouse::GetAsyncKeyState;

    let out = Arc::new(Mutex::new(std::io::stdout()));
    let tell = {
        let out = out.clone();
        move |word: &str| {
            if let Ok(mut w) = out.lock() {
                let _ = writeln!(w, "{word}");
                let _ = w.flush();
            }
        }
    };
    let stop_tell = tell.clone();
    let typed_tell = tell.clone();
    let answer_tell = tell.clone();
    let mic_tell = tell.clone();
    let overlay = bar.then(|| {
        Arc::new(Overlay::start_full(
            move || stop_tell("stop"),
            // what he typed in the bar's input box, for the server brain
            move |text| typed_tell(&serde_json::json!({"event": "typed", "text": text}).to_string()),
            // an answer button he himself pressed in her bubble
            move |id, i, choice| {
                answer_tell(&serde_json::json!({"event": "answer", "id": id, "i": i, "text": choice}).to_string())
            },
            // the microphone in the input box
            move |what| mic_tell(&serde_json::json!({"event": "mic", "do": what}).to_string()),
        ))
    });
    if let Some(overlay) = &overlay {
        // Pressing on the bar or drawer is him handling Viola, not him using the screen.
        let (overlay, tell) = (overlay.clone(), tell.clone());
        std::thread::spawn(move || loop {
            std::thread::sleep(Duration::from_millis(80));
            let down = unsafe { GetAsyncKeyState(0x01) } as u16 & 0x8000 != 0;
            if down && overlay.under_cursor() {
                tell("touch");
            }
        });
    }
    let (ask, asked) = std::sync::mpsc::channel::<serde_json::Value>();
    let cancel = Arc::new(Mutex::new(None::<Arc<std::sync::atomic::AtomicU64>>));
    if core {
        viola_agent::win::init_dpi();
        let (tell_back, cancel) = (tell.clone(), cancel.clone());
        std::thread::spawn(move || {
            unsafe {
                let _ = windows::Win32::System::Com::CoInitializeEx(
                    None,
                    windows::Win32::System::Com::COINIT_MULTITHREADED,
                );
            }
            let mut eyes = viola_agent::eyes::Eyes::new();
            if let (Ok(e), Ok(mut c)) = (&eyes, cancel.lock()) {
                *c = Some(e.cancel.clone());
            }
            for v in asked {
                let answer = match &mut eyes {
                    Ok(e) => e.handle(&v),
                    Err(why) => serde_json::json!({"id": v.get("id"), "error": why}),
                };
                tell_back(&answer.to_string());
            }
        });
        let hooked = viola_agent::hooks::start();
        tell(&serde_json::json!({"event": "ready", "hooks": hooked}).to_string());
        let tell = tell.clone();
        let typing_in = overlay.clone();
        std::thread::spawn(move || {
            // keys he types in the bar's input box (and Esc to close it) are for Viola: not him using the
            // screen, and never Esc twice; a moment after the box closes still counts
            let mut box_open = Instant::now() - Duration::from_secs(10);
            loop {
                std::thread::sleep(Duration::from_millis(25));
                if typing_in.as_ref().is_some_and(|o| o.composing()) {
                    box_open = Instant::now();
                }
                let quiet = box_open.elapsed() < Duration::from_millis(1500);
                if viola_agent::hooks::take_stop() && !quiet {
                    tell(r#"{"event":"esc"}"#);
                }
                if let Some(e) = viola_agent::hooks::take_user_input() {
                    if !quiet {
                        tell(&serde_json::json!({"event": "him", "what": e.describe()}).to_string());
                    }
                }
            }
        });
    }
    let text = |v: &serde_json::Value, k: &str| v.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string();
    for line in std::io::stdin().lock().lines() {
        let Ok(line) = line else { break };
        let Ok(v) = serde_json::from_str::<serde_json::Value>(&line) else {
            continue;
        };
        if core && v.get("op").is_some() {
            if text(&v, "op") == "cancel" {
                if let Some(c) = cancel.lock().ok().and_then(|c| c.clone()) {
                    c.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
                }
            } else {
                let _ = ask.send(v);
            }
            continue;
        }
        let kind = text(&v, "type");
        if kind == "close" {
            break;
        }
        let Some(overlay) = &overlay else { continue };
        let rect = |r: &serde_json::Value| -> Option<windows::Win32::Foundation::RECT> {
            let a = r.as_array()?;
            let n = |i: usize| a.get(i).and_then(|x| x.as_i64()).map(|x| x as i32);
            Some(windows::Win32::Foundation::RECT { left: n(0)?, top: n(1)?, right: n(2)?, bottom: n(3)? })
        };
        match kind.as_str() {
            "say" => overlay.say(&text(&v, "text")),
            "rest" => overlay.rest(v.get("listening").and_then(|x| x.as_bool()).unwrap_or(false)),
            "board" => {
                let list = |k: &str| -> Vec<serde_json::Value> {
                    v.get(k).and_then(|x| x.as_array()).cloned().unwrap_or_default()
                };
                let waiting = text(&v, "waiting");
                overlay.board(Board {
                    goal: text(&v, "goal"),
                    steps: list("steps").iter().filter_map(|s| s.as_str().map(str::to_string)).collect(),
                    waiting: (!waiting.is_empty()).then_some(waiting),
                    tasks: list("tasks")
                        .iter()
                        .map(|t| TaskRow {
                            label: text(t, "label"),
                            state: text(t, "state"),
                            started: t
                                .get("age")
                                .and_then(|a| a.as_f64())
                                .filter(|a| *a >= 0.0)
                                .and_then(|a| Instant::now().checked_sub(Duration::from_secs_f64(a))),
                            urgent: t.get("urgent").and_then(|u| u.as_bool()).unwrap_or(false),
                        })
                        .collect(),
                });
            }
            "point" => {
                let n = |k: &str| v.get(k).and_then(|x| x.as_i64()).unwrap_or(0) as i32;
                if v.get("go").and_then(|g| g.as_bool()).unwrap_or(false) {
                    overlay.show_at(n("x"), n("y"));
                } else {
                    overlay.point(n("x"), n("y"));
                }
            }
            "guide" => overlay.guide(v.get("rect").and_then(rect), &text(&v, "text")),
            "tap" => overlay.tap(),
            "title" => overlay.title(&text(&v, "text")),
            "chip" => overlay.chip(&text(&v, "kind"), &text(&v, "text")),
            "caption" => overlay.caption(
                &text(&v, "text"),
                &text(&v, "who"),
                v.get("done").and_then(|x| x.as_bool()).unwrap_or(true),
            ),
            "near" => {
                let n = |k: &str| v.get(k).and_then(|x| x.as_i64()).unwrap_or(0) as i32;
                overlay.near(n("l"), n("t"), n("r"), n("b"));
            }
            "ask" => {
                use windows::Win32::Foundation::RECT;
                let list = |k: &str| v.get(k).and_then(|c| c.as_array()).cloned().unwrap_or_default();
                let choices: Vec<String> = list("choices").iter().filter_map(|x| x.as_str().map(str::to_string)).collect();
                let spots: Vec<Option<RECT>> = list("spots").iter().map(rect).collect();
                let (id, words) = (text(&v, "id"), text(&v, "text"));
                if choices.is_empty() && words.is_empty() {
                    overlay.unask(&id);
                } else {
                    overlay.ask(&id, &words, &choices, &spots, v.get("rect").and_then(rect));
                }
            }
            "stopped" => overlay.stopped(&text(&v, "step"), &text(&v, "why")),
            "compose" => {
                if v.get("open").and_then(|x| x.as_bool()).unwrap_or(true) {
                    overlay.compose(Some(&text(&v, "text")));
                } else {
                    overlay.compose(None);
                }
            }
            "mic" => overlay.mic(&text(&v, "state"), v.get("level").and_then(|x| x.as_f64()).unwrap_or(0.0) as f32),
            "words" => overlay.words(&text(&v, "text")),
            "heard" => {
                let on = |k: &str| v.get(k).and_then(|x| x.as_bool()).unwrap_or(false);
                overlay.heard(&text(&v, "text"), on("send"), on("more"));
            }
            "passthrough" => overlay.passthrough(v.get("on").and_then(|x| x.as_bool()).unwrap_or(false)),
            _ => {}
        }
    }
    if let Some(overlay) = &overlay {
        overlay.close();
    }
    ExitCode::SUCCESS
}

/// The takeover bar's view of the run: the goal, the steps done, what's happening now.
#[cfg(windows)]
struct Bar {
    overlay: viola_agent::overlay::Overlay,
    goal: String,
    steps: Vec<String>,
    now: String,
    started: std::time::Instant,
}

#[cfg(windows)]
impl Bar {
    fn show(&mut self, now: String, waiting: Option<String>) {
        use viola_agent::overlay::{ActionCue, Board, TaskRow};
        use viola_agent::vee::Mood;
        if !self.now.is_empty() && waiting.is_none() {
            self.steps.push(std::mem::take(&mut self.now));
        }
        if let Some(w) = &waiting {
            self.overlay.event(
                Mood::Waiting,
                ActionCue::WaitingApproval,
                &format!("Waiting for you: {w}"),
            );
        } else if now.starts_with("verify:") {
            self.overlay.event(
                Mood::Thinking,
                ActionCue::Verifying,
                "Verifying screen result",
            );
        } else if now.starts_with("check:") {
            self.overlay
                .event(Mood::Thinking, ActionCue::Verifying, &now);
        } else {
            let cue = ActionCue::from_note(&now);
            let mood = if now.is_empty() {
                Mood::Thinking
            } else {
                Mood::Working
            };
            self.overlay.event(mood, cue, &now);
        }
        self.now = now;
        let label: String = self
            .goal
            .split_whitespace()
            .take(6)
            .collect::<Vec<_>>()
            .join(" ");
        self.overlay.board(Board {
            goal: self.goal.clone(),
            steps: self.steps.iter().rev().take(6).rev().cloned().collect(),
            waiting,
            tasks: vec![TaskRow {
                label,
                state: "running".into(),
                started: Some(self.started),
                urgent: false,
            }],
        });
    }
}

impl TerminalUser {
    fn bar_show(&mut self, _now: &str, _waiting: Option<&str>) {
        #[cfg(windows)]
        if let Some(b) = &mut self.bar {
            b.show(_now.to_string(), _waiting.map(String::from));
        }
    }
}

fn read_line() -> Option<String> {
    let stdin = std::io::stdin();
    if !stdin.is_terminal() && std::env::args().nth(1).as_deref() != Some("desk") {
        return None;
    }
    let mut line = String::new();
    stdin.lock().read_line(&mut line).ok()?;
    Some(line.trim().to_string())
}

impl User for TerminalUser {
    fn confirm(&mut self, summary: &str, element: &str, app: &str) -> bool {
        self.bar_show(
            "",
            Some(&format!("your yes to press \"{element}\" ({summary})")),
        );
        if std::env::args().nth(1).as_deref() == Some("desk") {
            println!(
                "@confirm {}",
                serde_json::json!({"summary":summary,"element":element,"app":app})
            );
            return read_line().as_deref() == Some("yes");
        }
        println!("\n  Needs your yes: {summary}");
        println!("  It will press \"{element}\" in {app}.");
        print!("  Type yes to allow, anything else to refuse: ");
        let _ = std::io::stdout().flush();
        matches!(
            read_line().as_deref().map(str::to_lowercase).as_deref(),
            Some("yes") | Some("y")
        )
    }

    fn answer(&mut self, question: &str) -> Option<String> {
        self.bar_show("", Some(question));
        if std::env::args().nth(1).as_deref() == Some("desk") {
            println!("@ask {}", serde_json::json!({"question":question}));
            return read_line().filter(|s| !s.is_empty());
        }
        println!("\n  Question: {question}");
        print!("  Your answer (Enter to stop here): ");
        let _ = std::io::stdout().flush();
        read_line().filter(|s| !s.is_empty())
    }

    fn progress(&mut self, step: usize, text: &str) {
        self.bar_show(text, None);
        if std::env::args().nth(1).as_deref() == Some("desk") {
            println!("@progress {}", serde_json::json!({"step":step,"text":text}));
            return;
        }
        // Long tasks: part headers stand out from the worker's steps under them.
        if step == 0 || text.starts_with("part ") {
            println!("== {text}");
        } else {
            println!("  {step:>2}. {text}");
        }
    }

    fn stopped(&self) -> bool {
        self.stop.is_stopped()
    }
}

#[cfg(windows)]
mod platform {
    use super::*;
    use std::time::{Duration, Instant};
    use viola_agent::action::Action;
    use viola_agent::agent::Desktop;
    use viola_agent::llm::{ChatPlanner, Provider};
    use viola_agent::reader::WinDesktop;
    use viola_agent::screen::Screen;
    use viola_agent::{gates, win};

    /// Marks the agent's own input, so its Esc presses don't count as the user's stop.
    struct Watched {
        inner: WinDesktop,
        stop: StopSignal,
        overlay: Option<viola_agent::overlay::Overlay>,
    }

    impl Desktop for Watched {
        fn read(&mut self) -> Screen {
            if let Some(o) = &self.overlay {
                o.event(
                    viola_agent::vee::Mood::Thinking,
                    viola_agent::overlay::ActionCue::Reading,
                    "Reading window",
                );
            }
            self.inner.read()
        }
        fn perform(&mut self, action: &Action, approved: bool) -> Result<(), String> {
            use viola_agent::overlay::ActionCue;
            use viola_agent::vee::Mood;
            if self.stop.is_stopped() {
                if let Some(o) = &self.overlay {
                    o.event(Mood::Cancelled, ActionCue::Cancelled, "Stopped by user");
                }
                return Err("stopped by the user".into());
            }
            // Taking over: if the user pressed a key, clicked or scrolled since the last action, they're
            // using the computer. Wait until they've let go for 3 s, then look at the screen again.
            if let Some(o) = &self.overlay {
                if let Some(e) = viola_agent::hooks::take_user_input() {
                    o.event(
                        Mood::Waiting,
                        ActionCue::Paused,
                        "Paused: you're using the screen",
                    );
                    println!("      (you {}: paused until you're done)", e.describe());
                    while viola_agent::hooks::quiet_for() < Duration::from_secs(3) {
                        if self.stop.is_stopped() {
                            o.event(Mood::Cancelled, ActionCue::Cancelled, "Stopped by user");
                            return Err("stopped by the user".into());
                        }
                        std::thread::sleep(Duration::from_millis(200));
                    }
                    let _ = viola_agent::hooks::take_user_input();
                    o.event(
                        Mood::Thinking,
                        ActionCue::Reading,
                        "Resuming: reading screen again",
                    );
                    return Err(format!(
                        "Paused: the user {} while you worked, so nothing was done. The screen may have changed: read it again, then carry on.",
                        e.describe()
                    ));
                }
            }
            self.stop.set_acting(true);
            // The bar lets the agent's own clicks through, so it never covers what she clicks.
            if let Some(o) = &self.overlay {
                let cue = match action {
                    Action::Tap { .. } => ActionCue::Clicking,
                    Action::Type { .. } | Action::Key { .. } => ActionCue::Typing,
                    Action::Scroll { .. } => ActionCue::Scrolling,
                    Action::Drag { .. } => ActionCue::Moving,
                    _ => ActionCue::Moving,
                };
                o.event(Mood::Working, cue, &action.describe());
                o.passthrough(true);
            }
            let r = self.inner.perform(action, approved);
            if let Some(o) = &self.overlay {
                o.passthrough(false);
                match &r {
                    Ok(()) => {
                        o.event(
                            Mood::Working,
                            ActionCue::Success,
                            &format!("{} ok", action.describe()),
                        );
                    }
                    Err(err) if err.starts_with("Paused:") => {
                        o.event(
                            Mood::Waiting,
                            ActionCue::Paused,
                            "Paused: you're using the screen",
                        );
                    }
                    Err(err) => {
                        // A failed click/action must never show a success tick.
                        let short: String = err.chars().take(48).collect();
                        o.event(
                            Mood::Failure,
                            ActionCue::Failure,
                            &format!("Failed: {short}"),
                        );
                    }
                }
            }
            self.stop.set_acting(false);
            r
        }
    }

    fn desktop() -> Result<WinDesktop, ExitCode> {
        WinDesktop::new().map_err(|e| {
            eprintln!("viola: {e}");
            ExitCode::FAILURE
        })
    }

    pub fn command(cmd: &str, args: &[String]) -> ExitCode {
        match cmd {
            "read" => {
                let Ok(mut d) = desktop() else {
                    return ExitCode::FAILURE;
                };
                if let Some(app) = flag(args, "--in") {
                    if let Err(e) = d.pin(app) {
                        eprintln!("viola: {e}");
                        return ExitCode::FAILURE;
                    }
                }
                let t = Instant::now();
                let s = d.snapshot();
                println!("{}", s.text());
                eprintln!(
                    "\n(read {} elements in {} ms)",
                    s.elements.len(),
                    t.elapsed().as_millis()
                );
                ExitCode::SUCCESS
            }
            "windows" => {
                win::init_dpi();
                for h in win::real_windows() {
                    let exe = win::exe_of(h);
                    let title = win::title_of(h);
                    let (mark, shown) = match gates::verdict(&exe, &title) {
                        gates::Verdict::Allowed => ("ok     ", title),
                        gates::Verdict::Blocked(_) => ("blocked", "(hidden)".into()),
                        gates::Verdict::Sensitive => ("private", "(hidden)".to_string()),
                    };
                    println!(
                        "  [{mark}] {:<22} {}",
                        win::app_name(h),
                        shown.chars().take(70).collect::<String>()
                    );
                }
                ExitCode::SUCCESS
            }
            "act" => {
                let Some(json) = positional(args).first().copied() else {
                    eprintln!("viola act needs a JSON action, e.g. viola act '{{\"action\":\"scroll\",\"dir\":\"down\"}}'");
                    return ExitCode::from(2);
                };
                let mut value: serde_json::Value = match serde_json::from_str(json) {
                    Ok(v) => v,
                    Err(e) => {
                        eprintln!("viola: bad JSON: {e}");
                        return ExitCode::from(2);
                    }
                };
                let Ok(mut d) = desktop() else {
                    return ExitCode::FAILURE;
                };
                d.takeover = args.iter().any(|a| a == "--takeover");
                if let Some(app) = flag(args, "--in") {
                    if let Err(e) = d.pin(app) {
                        eprintln!("viola: {e}");
                        return ExitCode::FAILURE;
                    }
                }
                let screen = d.snapshot(); // numbers refer to this fresh read
                eprintln!("acting in: {}", d.target_name());
                // {"name": "Text editor"} instead of a number: the element with that label in this read.
                if value.get("n").is_none() {
                    if let Some(name) = value.get("name").and_then(|v| v.as_str()) {
                        match screen
                            .elements
                            .iter()
                            .find(|e| e.name.eq_ignore_ascii_case(name))
                        {
                            Some(e) => value["n"] = serde_json::json!(e.n),
                            None => {
                                eprintln!(
                                    "viola: no element named \"{name}\" in {}",
                                    d.target_name()
                                );
                                return ExitCode::FAILURE;
                            }
                        }
                    }
                }
                let action = match Action::from_json(&value) {
                    Ok(a) => a,
                    Err(e) => {
                        eprintln!("viola: bad action: {e}");
                        return ExitCode::from(2);
                    }
                };
                let approved = args.iter().any(|a| a == "--yes");
                match d.perform(&action, approved) {
                    Ok(()) => {
                        println!("ok: {}\n", action.describe());
                        println!("{}", d.snapshot().text());
                        ExitCode::SUCCESS
                    }
                    Err(e) => {
                        eprintln!("refused or failed: {e}");
                        ExitCode::FAILURE
                    }
                }
            }
            "run" => run(args, None),
            _ => ExitCode::from(2),
        }
    }

    use viola_agent::{brain, local};
    pub fn desk() -> ExitCode {
        let Some(line) = read_line() else {
            return ExitCode::from(2);
        };
        let Ok(request) = serde_json::from_str::<local::Request>(&line) else {
            eprintln!("Invalid desktop request.");
            return ExitCode::from(2);
        };
        if request.goal.len() > 12000 || request.goal.contains(['\r', '\n', '\0']) {
            eprintln!("Use a single command line.");
            return ExitCode::from(2);
        }
        let mut args = vec!["--provider".into(), "ollama".into()];
        if request.background {
            args.push("--background".into());
        }
        if !request.model.is_empty() {
            args.extend(["--model".into(), request.model.clone()]);
        }
        run(&args, Some(request))
    }
    fn run(args: &[String], request: Option<local::Request>) -> ExitCode {
        let raw = request
            .as_ref()
            .map(|r| r.goal.clone())
            .unwrap_or_else(|| positional(args).join(" "));
        let goal = brain::normalize(&raw);
        if !goal.is_empty()
            && !args
                .iter()
                .any(|a| matches!(a.as_str(), "--rows" | "--long" | "--resume"))
        {
            let route = brain::route(&goal);
            let safe_navigation = matches!(
                goal.to_lowercase().as_str(),
                "next tab" | "scroll down" | "scroll up" | "page down" | "page up"
            ) && request
                .as_ref()
                .and_then(|r| r.target().ok())
                .is_some_and(|h| viola_agent::instant::instant(&goal, &win::exe_of(h)).is_some());
            if request.as_ref().is_some_and(|r| r.voice)
                && !safe_navigation
                && !matches!(
                    route,
                    brain::Route::Launch(_)
                        | brain::Route::Media(_)
                        | brain::Route::Check
                        | brain::Route::Tile(..)
                        | brain::Route::Project(_)
                        | brain::Route::Recall
                        | brain::Route::Switch(_)
                )
            {
                println!("Review this voice command and press Run to continue.");
                return ExitCode::from(3);
            }
            if route == brain::Route::Recall && request.is_none() {
                eprintln!("Choose the window in Viola first.");
                return ExitCode::from(3);
            }
            if route != brain::Route::Task {
                let recent = if route == brain::Route::Recall {
                    request
                        .as_ref()
                        .and_then(|r| r.previous.as_ref())
                        .and_then(|t| t.target().ok())
                } else if matches!(route,brain::Route::Project(ref p) if p=="this") {
                    request
                        .as_ref()
                        .and_then(|r| r.target().ok())
                        .or_else(|| request.is_none().then(win::foreground))
                } else {
                    None
                };
                return match local::execute(route, recent) {
                    Ok(s) => {
                        println!("{s}");
                        ExitCode::SUCCESS
                    }
                    Err(e) => {
                        eprintln!("{e}");
                        ExitCode::FAILURE
                    }
                };
            }
        }
        if goal.trim().is_empty() {
            eprintln!("viola run needs a goal, e.g. viola run \"open notepad and type hello\"");
            return ExitCode::from(2);
        }
        let provider = match Provider::resolve(flag(args, "--provider"), flag(args, "--model")) {
            Ok(p) => p,
            Err(e) => {
                eprintln!("viola: {e}");
                return ExitCode::from(2);
            }
        };
        let mut opts = agent::Options::default();
        if let Some(n) = flag(args, "--max-steps").and_then(|s| s.parse().ok()) {
            opts.max_steps = n;
        }
        let Ok(mut inner) = desktop() else {
            return ExitCode::FAILURE;
        };
        if let Some(r) = &request {
            if let Err(e) = r.target().and_then(|h| inner.pin_exact(h, !r.background)) {
                eprintln!("{e}");
                return ExitCode::from(3);
            }
        }
        if request.as_ref().is_some_and(|r| r.voice) {
            let screen = inner.snapshot();
            let Some(action) = viola_agent::instant::instant(&goal, &screen.app) else {
                eprintln!("Review this voice command first.");
                return ExitCode::from(3);
            };
            inner.settle_ms = 0;
            return match inner.perform(&action, false) {
                Ok(()) => {
                    println!("{}", action.describe());
                    ExitCode::SUCCESS
                }
                Err(e) => {
                    eprintln!("{e}");
                    ExitCode::FAILURE
                }
            };
        }
        // Takes over the screen like a person unless asked to work in the background.
        inner.takeover = !args.iter().any(|a| a == "--background");
        let stop = StopSignal::default();
        stop.watch_escape();
        // Taking over: Viola's bar and glow come up (Stop on the bar = Esc twice).
        let overlay = inner.takeover.then(|| {
            let s = stop.clone();
            viola_agent::overlay::Overlay::start(move || s.stop())
        });
        // Viola works with her own cursor on the overlay; --real-mouse uses the user's mouse instead.
        if !args.iter().any(|a| a == "--real-mouse") {
            inner.cursor = overlay.clone();
        }
        let mut d = Watched {
            inner,
            stop: stop.clone(),
            overlay: overlay.clone(),
        };
        let chat = ChatPlanner::new(provider.clone());
        let mut traced;
        let mut plain;
        let planner: &mut dyn agent::Planner = match flag(args, "--trace") {
            Some(path) => match agent::Traced::new(chat, path) {
                Ok(t) => {
                    traced = t;
                    &mut traced
                }
                Err(e) => {
                    eprintln!("viola: can't write the trace file {path}: {e}");
                    return ExitCode::from(2);
                }
            },
            None => {
                plain = chat;
                &mut plain
            }
        };
        let mut user = TerminalUser {
            stop: stop.clone(),
            bar: overlay.clone().map(|overlay| Bar {
                overlay,
                goal: goal.clone(),
                steps: Vec::new(),
                now: String::new(),
                started: Instant::now(),
            }),
        };
        if let Some(o) = &overlay {
            o.say(&format!("Starting: {goal}"));
        }
        println!(
            "viola {} | model {} | {} | Esc twice to stop",
            env!("CARGO_PKG_VERSION"),
            provider.label(),
            if d.inner.takeover {
                "taking over the screen: hands off the mouse and keyboard"
            } else {
                "working in the background"
            }
        );
        println!("Goal: {goal}");
        if let Some(app) = flag(args, "--in") {
            if let Err(e) = d.inner.pin(app) {
                eprintln!("viola: {e}");
                return ExitCode::from(2);
            }
        }
        let stamp = || {
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0)
        };
        let started = Instant::now();
        let mut log_path: Option<String> = None;
        let outcome = if let Some(csv) = flag(args, "--rows") {
            let table = match viola_agent::rows::Table::load(std::path::Path::new(csv)) {
                Ok(t) => t,
                Err(e) => {
                    eprintln!("viola: {e}");
                    return ExitCode::from(2);
                }
            };
            let ledger = match flag(args, "--resume") {
                Some("last") => match newest_log(true) {
                    Some(l) => l,
                    None => {
                        eprintln!("viola: no rows log in runs/ to resume");
                        return ExitCode::from(2);
                    }
                },
                Some(l) => l.to_string(),
                None => format!("runs/rows-{}.jsonl", stamp()),
            };
            log_path = Some(ledger.clone());
            println!(
                "Rows: {} rows from {csv}, key column \"{}\"; log in {ledger} (continue with --resume {ledger})",
                table.rows.len(),
                table.headers[0]
            );
            let mut ropts = viola_agent::rows::RowsOptions {
                ledger: Some(ledger.into()),
                ..Default::default()
            };
            if let Some(m) = flag(args, "--max-minutes").and_then(|s| s.parse::<u64>().ok()) {
                ropts.max_time = std::time::Duration::from_secs(m * 60);
            }
            if let Some(c) = flag(args, "--max-calls").and_then(|s| s.parse().ok()) {
                ropts.max_calls = c;
            }
            viola_agent::rows::run(&goal, &table, &mut d, planner, &mut user, &ropts)
        } else if args.iter().any(|a| a == "--long") || flag(args, "--resume").is_some() {
            let ledger = match flag(args, "--resume") {
                Some("last") => match newest_log(false) {
                    Some(l) => l,
                    None => {
                        eprintln!("viola: no long-task log in runs/ to resume");
                        return ExitCode::from(2);
                    }
                },
                Some(l) => l.to_string(),
                None => format!("runs/{}.jsonl", stamp()),
            };
            log_path = Some(ledger.clone());
            println!("Long task: part by part, log in {ledger} (resume with --resume {ledger})");
            let mut lopts = viola_agent::long::LongOptions {
                ledger: Some(ledger.into()),
                worker: opts.clone(),
                ..Default::default()
            };
            if let Some(m) = flag(args, "--max-minutes").and_then(|s| s.parse::<u64>().ok()) {
                lopts.max_time = std::time::Duration::from_secs(m * 60);
            }
            if let Some(c) = flag(args, "--max-calls").and_then(|s| s.parse().ok()) {
                lopts.max_calls = c;
            }
            viola_agent::long::run(&goal, &mut d, planner, &mut user, &lopts)
        } else {
            agent::run(&goal, &mut d, planner, &mut user, &opts)
        };
        if let Some(o) = &overlay {
            match &outcome {
                Outcome::Done(_) => {
                    o.event(
                        viola_agent::vee::Mood::Success,
                        viola_agent::overlay::ActionCue::Success,
                        "Done",
                    );
                }
                Outcome::NeedsUser(_) => {
                    o.event(
                        viola_agent::vee::Mood::Waiting,
                        viola_agent::overlay::ActionCue::WaitingApproval,
                        "Waiting for your reply",
                    );
                }
                Outcome::Stopped(_) => {
                    o.event(
                        viola_agent::vee::Mood::Cancelled,
                        viola_agent::overlay::ActionCue::Cancelled,
                        "Stopped",
                    );
                }
                Outcome::Failed(_) => {
                    o.event(
                        viola_agent::vee::Mood::Failure,
                        viola_agent::overlay::ActionCue::Failure,
                        "Task failed",
                    );
                }
            }
            o.close();
        }
        let secs = started.elapsed().as_secs_f32();
        let (label, text, code) = match outcome {
            Outcome::Done(s) => ("Done", s, ExitCode::SUCCESS),
            Outcome::NeedsUser(q) => ("Needs you", q, ExitCode::from(3)),
            Outcome::Stopped(s) => ("Stopped", s, ExitCode::from(4)),
            Outcome::Failed(s) => ("Failed", s, ExitCode::FAILURE),
        };
        let (calls, tokens) = planner.usage();
        if request.is_some() {
            println!(
                "@result {}",
                serde_json::json!({"label":label,"calls":calls,"text":text})
            );
        } else {
            println!("\n{label} ({secs:.1} s, {calls} model calls, {tokens} tokens): {text}");
        }
        if let Some(log) = &log_path {
            match write_receipt(log) {
                Ok(out) => println!("Receipt (every step with its proof on screen): {out}"),
                Err(e) => eprintln!("viola: no receipt: {e}"),
            }
        }
        code
    }
}

// The Linux commands. Compiled on Windows too, where they aren't used, so that they keep up with the rest.
#[cfg_attr(windows, allow(dead_code))]
#[path = "linux/cli.rs"]
mod linux_cli;
#[cfg(not(windows))]
use linux_cli as platform;
