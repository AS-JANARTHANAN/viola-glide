//! `viola read | windows | act | run | shot` on Linux: the part of `main.rs` that talks to the terminal. It belongs
//! to the program, not to the library, and is compiled on every system so that it can't fall behind.

use std::process::ExitCode;
use std::time::Instant;

use super::{agent, flag, newest_log, positional, write_receipt, Outcome, TerminalUser};
use viola_agent::agent::{Desktop, Planner};
use viola_agent::linux::app::{self, Way};
use viola_agent::linux::desktop::Machine;
use viola_agent::linux::watch::Watch;
use viola_agent::linux::words::OnLinux;
use viola_agent::linux::os;
use viola_agent::llm::{ChatPlanner, Provider};
use viola_agent::stop::StopSignal;
use viola_agent::{brain, doctor, long, rows};

const NEEDS_USER: u8 = 3;
const STOPPED: u8 = 4;

fn wrong(what: impl std::fmt::Display) -> ExitCode {
    eprintln!("viola: {what}");
    ExitCode::from(2)
}

fn failed(what: impl std::fmt::Display) -> ExitCode {
    eprintln!("viola: {what}");
    ExitCode::FAILURE
}

pub fn command(cmd: &str, args: &[String]) -> ExitCode {
    let acts = matches!(cmd, "act" | "run");
    let words = positional(args);
    // "hey viola" alone is no task either.
    let empty = match cmd {
        "run" => brain::normalize(&words.join(" ")).trim().is_empty(),
        "act" => words.is_empty(),
        _ => false,
    };
    if empty {
        let example = if cmd == "act" { r#"'{"action":"tap","name":"Save"}'"# } else { "\"open the calculator\"" };
        return wrong(format!("{cmd} needs something to do, e.g. viola {cmd} {example}"));
    }
    let _lock = match acts.then(os::lock).transpose() {
        Ok(l) => l,
        Err(e) => return failed(e),
    };
    let watch = Watch::default();
    let mut pc = match os::connect(&watch, acts) {
        Ok(pc) => pc,
        Err(e) => return failed(e),
    };
    if cmd == "windows" {
        println!("{}", app::list(&mut pc));
        return ExitCode::SUCCESS;
    }
    let mut d = match app::desktop(pc, watch, flag(args, "--in")) {
        Ok(d) => d,
        Err(e) => return failed(e),
    };
    let has = |switch: &str| args.iter().any(|a| a == switch);
    match cmd {
        "read" => {
            let t = Instant::now();
            let s = d.read();
            println!("{}", s.text());
            eprintln!("\n(read {} elements in {} ms)", s.elements.len(), t.elapsed().as_millis());
            ExitCode::SUCCESS
        }
        "act" => {
            d.inner.takeover = has("--takeover");
            match app::act(&mut d, words[0], has("--yes")) {
                Ok(s) => {
                    println!("{s}");
                    ExitCode::SUCCESS
                }
                Err(e) => {
                    eprintln!("refused or failed: {e}");
                    ExitCode::FAILURE
                }
            }
        }
        "shot" => {
            let Some(file) = words.first() else {
                return wrong("shot needs a file name, e.g. viola shot window.jpg");
            };
            d.read();
            let all = d.inner.machine.windows();
            let Some(id) = d.inner.window_id().filter(|id| all.iter().any(|w| w.id == *id)) else {
                return failed("there is no window to take a picture of");
            };
            match d.inner.machine.picture(id).and_then(|(w, h, rgb)| {
                let e = jpeg_encoder::Encoder::new_file(file, 85).map_err(|e| e.to_string())?;
                e.encode(&rgb, w as u16, h as u16, jpeg_encoder::ColorType::Rgb).map_err(|e| e.to_string())
            }) {
                Ok(()) => {
                    println!("Saved {file}");
                    ExitCode::SUCCESS
                }
                Err(e) => failed(e),
            }
        }
        _ => run(&mut d, &words.join(" "), args),
    }
}

/// The log of a long run: a new one, or the one to go on with.
fn log_file(args: &[String], for_rows: bool) -> Result<String, String> {
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs());
    match flag(args, "--resume") {
        Some("last") => newest_log(for_rows).ok_or_else(|| "there is no such log in runs/ to go on with".into()),
        Some(l) => Ok(l.into()),
        None => Ok(format!("runs/{}{now}.jsonl", if for_rows { "rows-" } else { "" })),
    }
}

fn run<M: Machine>(d: &mut app::Mine<M>, said: &str, args: &[String]) -> ExitCode {
    let has = |switch: &str| args.iter().any(|a| a == switch);
    let number = |name: &str| flag(args, name).and_then(|s| s.parse::<u64>().ok());
    let goal = brain::normalize(said);
    d.inner.takeover = !has("--background");
    d.inner.real_mouse = has("--real-mouse");
    let plain = !["--rows", "--long", "--resume"].iter().any(|s| has(s));
    if plain {
        if let Some(r) = app::simple(d, &goal, || doctor::run().to_string()) {
            return match r {
                Ok(s) => {
                    println!("{s}");
                    ExitCode::SUCCESS
                }
                Err(e) => failed(e),
            };
        }
    }
    let provider = match Provider::resolve(flag(args, "--provider"), flag(args, "--model")) {
        Ok(p) => p,
        Err(e) => return wrong(e),
    };
    let chat = OnLinux(ChatPlanner::new(provider.clone()));
    let mut planner: Box<dyn Planner> = match flag(args, "--trace") {
        None => Box::new(chat),
        Some(path) => match agent::Traced::new(chat, path) {
            Ok(t) => Box::new(t),
            Err(e) => return wrong(format!("can't write the trace file {path}: {e}")),
        },
    };
    let mut steps = agent::Options::default();
    if let Some(n) = number("--max-steps") {
        steps.max_steps = n as usize;
    }
    let time = number("--max-minutes").map(|m| std::time::Duration::from_secs(m * 60));
    let calls = number("--max-calls");
    let mut log = None;
    let way = if let Some(csv) = flag(args, "--rows") {
        let (table, file) = match rows::Table::load(std::path::Path::new(csv)).and_then(|t| Ok((t, log_file(args, true)?))) {
            Ok(r) => r,
            Err(e) => return wrong(e),
        };
        log = Some(file.clone());
        let mut o = rows::RowsOptions { ledger: Some(file.into()), ..Default::default() };
        o.max_time = time.unwrap_or(o.max_time);
        o.max_calls = calls.unwrap_or(o.max_calls);
        Way::Rows(table, o)
    } else if !plain {
        let file = match log_file(args, false) {
            Ok(f) => f,
            Err(e) => return wrong(e),
        };
        log = Some(file.clone());
        let mut o = long::LongOptions { ledger: Some(file.into()), worker: steps, ..Default::default() };
        o.max_time = time.unwrap_or(o.max_time);
        o.max_calls = calls.unwrap_or(o.max_calls);
        Way::Long(o)
    } else {
        Way::Steps(steps)
    };
    println!("viola {} (Linux, experimental) | model {}", env!("CARGO_PKG_VERSION"), provider.label());
    println!("Hands off the mouse and keyboard while it works. Esc twice stops it.");
    println!("Goal: {goal}");
    if let Some(l) = &log {
        println!("Log: {l} (go on later with --resume {l})");
    }
    let user = TerminalUser {
        stop: StopSignal::default(),
        #[cfg(windows)]
        bar: None,
    };
    let started = Instant::now();
    let outcome = app::run(d, &goal, planner.as_mut(), user, way);
    let (label, text, code) = match outcome {
        Outcome::Done(s) => ("Done", s, ExitCode::SUCCESS),
        Outcome::NeedsUser(s) => ("Needs you", s, ExitCode::from(NEEDS_USER)),
        Outcome::Stopped(s) => ("Stopped", s, ExitCode::from(STOPPED)),
        Outcome::Failed(s) => ("Failed", s, ExitCode::FAILURE),
    };
    let (calls, tokens) = planner.usage();
    let secs = started.elapsed().as_secs_f32();
    println!("\n{label} ({secs:.1} s, {calls} model calls, {tokens} tokens): {text}");
    if let Some(l) = log {
        match write_receipt(&l) {
            Ok(out) => println!("Receipt (every step with its proof on screen): {out}"),
            Err(e) => eprintln!("viola: no receipt: {e}"),
        }
    }
    code
}
