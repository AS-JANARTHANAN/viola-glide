//! Rows mode: the same job for every row of a CSV file (enter each customer into an app, fill each form).
//!
//! What makes it safe to leave running:
//! - **No step twice.** Before a row is started, the code (not the model) reads the screen. If the row's key
//!   (its first column, e.g. a customer ID) already shows anywhere but inside an input field (a saved list,
//!   a status line), the row is logged as already there and skipped. So a crash between pressing Save and
//!   writing the log can't produce a duplicate.
//! - **Proof, not claims.** A row only counts as done when the screen shows its key, and the screen line
//!   that shows it is written to the log as evidence. The model saying "done" is not enough.
//! - **Survives a crash.** Every row goes into a ledger (one JSON line each); a restart skips every row the
//!   ledger has proof for.
//! - **Cheap.** No manager model: the row list is the plan. When the screen shows the key the worker stops
//!   at once, so a row usually costs one model call.

use std::io::Write;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

use crate::agent::{self, Desktop, Outcome, Planner, User};

/// A CSV file: a header line, then one row per line.
#[derive(Debug, Clone, PartialEq)]
pub struct Table {
    pub headers: Vec<String>,
    pub rows: Vec<Vec<String>>,
}

/// Splits one CSV line; double quotes may wrap a value with commas, `""` is a quote inside one.
fn split_line(line: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut quoted = false;
    let mut chars = line.chars().peekable();
    while let Some(c) = chars.next() {
        match c {
            '"' if quoted && chars.peek() == Some(&'"') => {
                cur.push('"');
                chars.next();
            }
            '"' => quoted = !quoted,
            ',' if !quoted => out.push(std::mem::take(&mut cur).trim().to_string()),
            _ => cur.push(c),
        }
    }
    out.push(cur.trim().to_string());
    out
}

impl Table {
    pub fn parse(text: &str) -> Result<Table, String> {
        let mut lines = text
            .trim_start_matches('\u{feff}')
            .lines()
            .filter(|l| !l.trim().is_empty());
        let headers = split_line(lines.next().ok_or("The file is empty.")?);
        if headers.iter().all(String::is_empty) {
            return Err("The first line should name the columns.".into());
        }
        let rows: Vec<Vec<String>> = lines.map(split_line).collect();
        if rows.is_empty() {
            return Err("The file has a header line but no rows.".into());
        }
        if let Some((i, r)) = rows
            .iter()
            .enumerate()
            .find(|(_, r)| r.len() != headers.len())
        {
            return Err(format!(
                "Row {} has {} values but the header names {} columns.",
                i + 1,
                r.len(),
                headers.len()
            ));
        }
        Ok(Table { headers, rows })
    }

    pub fn load(path: &std::path::Path) -> Result<Table, String> {
        let text = std::fs::read_to_string(path)
            .map_err(|e| format!("Can't read {}: {e}", path.display()))?;
        Table::parse(&text)
    }
}

/// One line of the rows ledger.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct RowEntry {
    /// 1-based row number in the file (not counting the header).
    pub row: usize,
    pub key: String,
    /// "done", "already_there", "failed", "stopped"
    pub result: String,
    /// The screen line that shows the key (for done / already_there), or what went wrong.
    pub evidence: String,
    pub secs: f32,
    pub calls: u64,
}

impl RowEntry {
    fn proven(&self) -> bool {
        self.result == "done" || self.result == "already_there"
    }
}

pub fn load_ledger(path: &std::path::Path) -> Vec<RowEntry> {
    std::fs::read_to_string(path)
        .unwrap_or_default()
        .lines()
        .filter_map(|l| serde_json::from_str(l).ok())
        .collect()
}

#[derive(Debug, Clone)]
pub struct RowsOptions {
    pub ledger: Option<PathBuf>,
    pub max_calls: u64,
    pub max_time: Duration,
    /// Rows in a row that fail before the run stops (something bigger is wrong).
    pub max_failures: usize,
    /// Tries per row.
    pub tries: usize,
    pub worker: agent::Options,
}

impl Default for RowsOptions {
    fn default() -> Self {
        RowsOptions {
            ledger: None,
            max_calls: 1500,
            max_time: Duration::from_secs(4 * 60 * 60),
            max_failures: 3,
            tries: 2,
            worker: agent::Options {
                max_steps: 12,
                ..agent::Options::default()
            },
        }
    }
}

/// What the worker is told for one row.
pub fn row_goal(goal: &str, headers: &[String], row: &[String], retry: Option<&str>) -> String {
    let mut s =
        format!("Your part: {goal}\nDo it for THIS record only, with exactly these values:\n");
    for (h, v) in headers.iter().zip(row) {
        s.push_str(&format!("  {h}: {v}\n"));
    }
    s.push_str(
        "Put each value in the field whose label matches its name, then press the button that saves or submits. \
         Type values exactly as given. The user already said yes to pressing the button the task names, for every \
         record: press it, don't ask. If this record already shows as saved, reply done without adding it again.",
    );
    if let Some(why) = retry {
        s.push_str(&format!(
            "\nThe last try didn't save it: {why}. Read the screen (a message may say what's wrong), fix it, and save."
        ));
    }
    s
}

struct Ledger {
    entries: Vec<RowEntry>,
    file: Option<std::fs::File>,
}

impl Ledger {
    fn open(path: Option<&std::path::Path>) -> Ledger {
        let entries = path.map(load_ledger).unwrap_or_default();
        let file = path.and_then(|p| {
            if let Some(dir) = p.parent() {
                let _ = std::fs::create_dir_all(dir);
            }
            std::fs::OpenOptions::new()
                .create(true)
                .append(true)
                .open(p)
                .ok()
        });
        Ledger { entries, file }
    }

    fn push(&mut self, e: RowEntry) {
        if let Some(f) = self.file.as_mut() {
            if let Ok(line) = serde_json::to_string(&e) {
                let _ = writeln!(f, "{line}");
                let _ = f.flush();
            }
        }
        self.entries.push(e);
    }

    fn proven(&self, row: usize) -> bool {
        self.entries.iter().any(|e| e.row == row && e.proven())
    }
}

/// Totals for the closing message.
fn summary(table: &Table, ledger: &Ledger) -> (usize, usize, Vec<usize>) {
    let mut done = 0;
    let mut there = 0;
    let mut open = Vec::new();
    for row in 1..=table.rows.len() {
        match ledger
            .entries
            .iter()
            .rev()
            .find(|e| e.row == row && e.proven())
        {
            Some(e) if e.result == "done" => done += 1,
            Some(_) => there += 1,
            None => open.push(row),
        }
    }
    (done, there, open)
}

fn list(rows: &[usize]) -> String {
    let shown: Vec<String> = rows.iter().take(12).map(usize::to_string).collect();
    let more = if rows.len() > 12 {
        format!(" and {} more", rows.len() - 12)
    } else {
        String::new()
    };
    format!("{}{more}", shown.join(", "))
}

/// The user's goal is their yes for the button it names: "press Save record" approves Save record for every
/// row, so an unattended run doesn't stall on a question nobody is there to answer. Anything else still goes
/// to the user, and the code's gates (no payments, ever) apply as always.
struct GoalApproves<'a> {
    inner: &'a mut dyn User,
    goal: String,
}

impl GoalApproves<'_> {
    fn named_in_goal(&self, element: &str) -> bool {
        let el = element.trim().trim_end_matches(':');
        el.chars().filter(|c| c.is_alphanumeric()).count() >= 3
            && crate::screen::has_word(&self.goal, el)
    }
}

impl User for GoalApproves<'_> {
    fn confirm(&mut self, summary: &str, element: &str, app: &str) -> bool {
        if self.named_in_goal(element) {
            self.inner.progress(
                0,
                &format!("\"{}\": yes, your goal names it", element.trim()),
            );
            return true;
        }
        self.inner.confirm(summary, element, app)
    }
    fn answer(&mut self, question: &str) -> Option<String> {
        self.inner.answer(question)
    }
    fn progress(&mut self, step: usize, text: &str) {
        self.inner.progress(step, text)
    }
    fn stopped(&self) -> bool {
        self.inner.stopped()
    }
}

/// Do `goal` once for every row of `table` that the ledger has no proof for.
pub fn run(
    goal: &str,
    table: &Table,
    desktop: &mut dyn Desktop,
    planner: &mut dyn Planner,
    user: &mut dyn User,
    opts: &RowsOptions,
) -> Outcome {
    let mut approves = GoalApproves {
        inner: user,
        goal: goal.to_string(),
    };
    let user: &mut dyn User = &mut approves;
    let started = Instant::now();
    let mut ledger = Ledger::open(opts.ledger.as_deref());
    let total = table.rows.len();
    let already = (1..=total).filter(|&r| ledger.proven(r)).count();
    if already > 0 {
        user.progress(
            0,
            &format!("resuming: {already} of {total} rows already have proof in the log"),
        );
    }
    let mut fails_in_a_row = 0usize;

    for (i, row) in table.rows.iter().enumerate() {
        let n = i + 1;
        if ledger.proven(n) {
            continue;
        }
        let key = row.first().cloned().unwrap_or_default();
        let stop_note = |ledger: &Ledger| {
            let (done, there, open) = summary(table, ledger);
            format!(
                "{} of {total} rows have proof ({done} entered, {there} were already there); {} left. Run again with the same log to continue.",
                done + there,
                open.len()
            )
        };
        if user.stopped() {
            return Outcome::Stopped(format!("Stopped by the user. {}", stop_note(&ledger)));
        }
        if started.elapsed() > opts.max_time {
            return Outcome::Failed(format!("Stopped at the time limit. {}", stop_note(&ledger)));
        }
        if planner.usage().0 >= opts.max_calls {
            return Outcome::Failed(format!(
                "Stopped at the limit of {} model calls. {}",
                opts.max_calls,
                stop_note(&ledger)
            ));
        }

        let t = Instant::now();
        let calls_before = planner.usage().0;
        let screen = desktop.read();
        if screen.target_closed() {
            return Outcome::Failed(format!(
                "{} before row {n}. Open it again and rerun with the same log. {}",
                screen.header[0].trim_start_matches("Window: (closed) "),
                stop_note(&ledger)
            ));
        }
        // Checked by code before any model call: is this row already saved?
        if let Some(line) = screen.shown_outside_fields(&key) {
            user.progress(
                n,
                &format!("row {n}/{total} ({key}): already there, skipped"),
            );
            ledger.push(RowEntry {
                row: n,
                key,
                result: "already_there".into(),
                evidence: line,
                secs: t.elapsed().as_secs_f32(),
                calls: 0,
            });
            continue;
        }

        user.progress(n, &format!("row {n}/{total}: {key}"));
        let mut wopts = opts.worker.clone();
        wopts.verify = false; // the code checks the screen itself
        wopts.done_when_shown = Some(key.clone());
        let mut why: Option<String> = None;
        let mut proof: Option<String> = None;
        for _ in 0..opts.tries.max(1) {
            let outcome = agent::run(
                &row_goal(goal, &table.headers, row, why.as_deref()),
                desktop,
                planner,
                user,
                &wopts,
            );
            match outcome {
                Outcome::Stopped(_) => {
                    ledger.push(RowEntry {
                        row: n,
                        key,
                        result: "stopped".into(),
                        evidence: "stopped by the user during this row".into(),
                        secs: t.elapsed().as_secs_f32(),
                        calls: planner.usage().0 - calls_before,
                    });
                    return Outcome::Stopped(format!(
                        "Stopped by the user. {}",
                        stop_note(&ledger)
                    ));
                }
                Outcome::NeedsUser(q) => {
                    return Outcome::NeedsUser(format!("Row {n} ({key}): {q}"));
                }
                // No model, no point going on: stop with nothing marked failed, so a rerun picks this row up.
                Outcome::Failed(e) if e.starts_with("The model didn't answer") => {
                    return Outcome::Failed(format!(
                        "{} at row {n} ({key}). Nothing was marked failed. {}",
                        crate::screen::tidy(&e, 200),
                        stop_note(&ledger)
                    ));
                }
                other => {
                    let after = desktop.read();
                    if after.target_closed() {
                        ledger.push(RowEntry {
                            row: n,
                            key,
                            result: "failed".into(),
                            evidence: "the app window closed during this row".into(),
                            secs: t.elapsed().as_secs_f32(),
                            calls: planner.usage().0 - calls_before,
                        });
                        return Outcome::Failed(format!(
                            "The app closed during row {n} (it may have crashed). Open it again and rerun with the same log: a row it saved is found on screen and not entered twice. {}",
                            stop_note(&ledger)
                        ));
                    }
                    if let Some(line) = after.shown_outside_fields(&key) {
                        proof = Some(line);
                        break;
                    }
                    why = Some(match other {
                        Outcome::Done(s) => format!(
                            "the worker said done ({}) but {key} doesn't show on screen",
                            crate::screen::tidy(&s, 80)
                        ),
                        Outcome::Failed(s) => crate::screen::tidy(&s, 160),
                        _ => String::new(),
                    });
                }
            }
        }
        let calls = planner.usage().0 - calls_before;
        match proof {
            Some(line) => {
                fails_in_a_row = 0;
                ledger.push(RowEntry {
                    row: n,
                    key,
                    result: "done".into(),
                    evidence: line,
                    secs: t.elapsed().as_secs_f32(),
                    calls,
                });
            }
            None => {
                fails_in_a_row += 1;
                let why = why.unwrap_or_default();
                user.progress(n, &format!("row {n} ({key}) failed: {why}"));
                ledger.push(RowEntry {
                    row: n,
                    key,
                    result: "failed".into(),
                    evidence: why.clone(),
                    secs: t.elapsed().as_secs_f32(),
                    calls,
                });
                if fails_in_a_row >= opts.max_failures {
                    return Outcome::Failed(format!(
                        "{fails_in_a_row} rows in a row failed (last: {why}). {}",
                        stop_note(&ledger)
                    ));
                }
            }
        }
    }

    let (done, there, open) = summary(table, &ledger);
    let calls = planner.usage().0;
    if open.is_empty() {
        Outcome::Done(format!(
            "All {total} rows have proof on screen: {done} entered now or earlier, {there} were already there ({calls} model calls this run)."
        ))
    } else {
        Outcome::Failed(format!(
            "{} of {total} rows have proof; rows {} failed. Run again with the same log to retry only those.",
            done + there,
            list(&open)
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::action::Action;
    use crate::screen::{Element, Screen};
    use serde_json::{json, Value};

    /// A form like the benchmark app: fields 1-3, Save (4), then the saved list.
    struct Form {
        fields: [String; 3],
        saved: Vec<String>,
        /// Crash after this many saves (the next perform panics as if the process died).
        crash_after: Option<usize>,
    }

    impl Form {
        fn new() -> Self {
            Form {
                fields: Default::default(),
                saved: vec![],
                crash_after: None,
            }
        }
    }

    impl Desktop for Form {
        fn read(&mut self) -> Screen {
            let mut elements = vec![];
            for (i, label) in ["ID", "Name", "City"].iter().enumerate() {
                elements.push(Element {
                    n: i + 1,
                    role: "field".into(),
                    name: label.to_string(),
                    value: self.fields[i].clone(),
                });
            }
            elements.push(Element {
                n: 4,
                role: "button".into(),
                name: "Save record".into(),
                value: String::new(),
            });
            for (j, s) in self.saved.iter().rev().enumerate() {
                elements.push(Element {
                    n: 5 + j,
                    role: "item".into(),
                    name: s.clone(),
                    value: String::new(),
                });
            }
            Screen {
                app: "entry.exe".into(),
                title: "Customer Entry".into(),
                header: vec!["Window: Customer Entry".into()],
                elements,
                truncated: false,
            }
        }
        fn perform(&mut self, action: &Action, _approved: bool) -> Result<(), String> {
            match action {
                Action::Type { n, text } if (1..=3).contains(n) => {
                    self.fields[n - 1] = text.clone()
                }
                Action::Tap { n: 4 } => {
                    if self.fields.iter().any(String::is_empty) {
                        return Ok(());
                    }
                    self.saved.push(self.fields.join(" | "));
                    self.fields = Default::default();
                    if self.crash_after == Some(self.saved.len()) {
                        panic!("crash");
                    }
                }
                _ => {}
            }
            Ok(())
        }
    }

    /// Fills the record named in the prompt: one reply with every action.
    struct Typist {
        calls: u64,
    }

    impl Planner for Typist {
        fn usage(&self) -> (u64, u64) {
            (self.calls, 0)
        }
        fn decide(&mut self, _system: &str, prompt: &str) -> Result<Value, String> {
            self.calls += 1;
            let val = |name: &str| {
                prompt
                    .lines()
                    .find_map(|l| l.trim().strip_prefix(&format!("{name}: ")))
                    .unwrap_or("")
                    .to_string()
            };
            Ok(json!({"actions": [
                {"action": "type", "n": 1, "name": "ID", "text": val("id")},
                {"action": "type", "n": 2, "name": "Name", "text": val("name")},
                {"action": "type", "n": 3, "name": "City", "text": val("city")},
                {"action": "tap", "n": 4, "name": "Save record"}
            ]}))
        }
    }

    struct Quiet;
    impl User for Quiet {
        fn progress(&mut self, _: usize, _: &str) {}
        fn confirm(&mut self, _: &str, _: &str, _: &str) -> bool {
            false
        }
        fn answer(&mut self, _: &str) -> Option<String> {
            None
        }
        fn stopped(&self) -> bool {
            false
        }
    }

    fn table(n: usize) -> Table {
        let mut csv = String::from("id,name,city\n");
        for i in 1..=n {
            csv.push_str(&format!("C{i:03},Person {i},Town {i}\n"));
        }
        Table::parse(&csv).unwrap()
    }

    fn temp_ledger(tag: &str) -> PathBuf {
        let p = std::env::temp_dir().join(format!("viola-rows-{tag}-{}.jsonl", std::process::id()));
        let _ = std::fs::remove_file(&p);
        p
    }

    #[test]
    fn parses_csv_with_quotes() {
        let t = Table::parse("id,name\n1,\"Rao, Asha\"\n2,\"say \"\"hi\"\"\"\n").unwrap();
        assert_eq!(t.rows[0], vec!["1", "Rao, Asha"]);
        assert_eq!(t.rows[1][1], "say \"hi\"");
        assert!(Table::parse("id,name\n1\n").is_err());
    }

    #[test]
    fn each_row_costs_one_call_and_is_proven_on_screen() {
        let t = table(5);
        let mut form = Form::new();
        let mut brain = Typist { calls: 0 };
        let path = temp_ledger("one-call");
        let opts = RowsOptions {
            ledger: Some(path.clone()),
            ..Default::default()
        };
        let out = run(
            "Add each customer",
            &t,
            &mut form,
            &mut brain,
            &mut Quiet,
            &opts,
        );
        assert!(matches!(out, Outcome::Done(_)), "{out:?}");
        assert_eq!(form.saved.len(), 5);
        assert_eq!(brain.calls, 5);
        let ledger = load_ledger(&path);
        assert!(ledger.iter().all(|e| e.result == "done"));
        assert!(ledger[2].evidence.contains("C003 | Person 3"));
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn a_crash_after_saving_never_makes_a_duplicate() {
        let t = table(6);
        let path = temp_ledger("crash");
        let opts = RowsOptions {
            ledger: Some(path.clone()),
            ..Default::default()
        };
        let mut form = Form::new();
        form.crash_after = Some(3); // row 3 is saved, then the process dies before the log line
        let crashed = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let mut brain = Typist { calls: 0 };
            run(
                "Add each customer",
                &t,
                &mut form,
                &mut brain,
                &mut Quiet,
                &opts,
            )
        }));
        assert!(crashed.is_err());
        assert_eq!(
            load_ledger(&path).len(),
            2,
            "rows 1-2 logged, row 3 saved but not logged"
        );

        // Restart with the same log and the same app state.
        form.crash_after = None;
        let mut brain = Typist { calls: 0 };
        let out = run(
            "Add each customer",
            &t,
            &mut form,
            &mut brain,
            &mut Quiet,
            &opts,
        );
        assert!(matches!(out, Outcome::Done(_)), "{out:?}");
        let ids: Vec<&str> = form.saved.iter().map(|s| &s[..4]).collect();
        assert_eq!(ids, ["C001", "C002", "C003", "C004", "C005", "C006"]);
        assert_eq!(
            brain.calls, 3,
            "rows 4-6 only; row 3 was seen on screen and skipped"
        );
        let ledger = load_ledger(&path);
        let row3 = ledger.iter().find(|e| e.row == 3).unwrap();
        assert_eq!(row3.result, "already_there");
        assert_eq!(row3.calls, 0);
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn a_claimed_done_without_proof_is_a_failure() {
        struct Liar;
        impl Planner for Liar {
            fn decide(&mut self, _: &str, _: &str) -> Result<Value, String> {
                Ok(json!({"action": "done", "summary": "saved it"}))
            }
        }
        let t = table(4);
        let mut form = Form::new();
        let out = run(
            "Add each customer",
            &t,
            &mut form,
            &mut Liar,
            &mut Quiet,
            &RowsOptions::default(),
        );
        match out {
            Outcome::Failed(s) => assert!(s.contains("3 rows in a row failed"), "{s}"),
            o => panic!("{o:?}"),
        }
        assert!(form.saved.is_empty());
    }

    #[test]
    fn a_model_outage_stops_the_run_without_failing_rows() {
        struct Down;
        impl Planner for Down {
            fn decide(&mut self, _: &str, _: &str) -> Result<Value, String> {
                Err("429 quota".into())
            }
        }
        let path = temp_ledger("outage");
        let opts = RowsOptions {
            ledger: Some(path.clone()),
            ..Default::default()
        };
        let out = run(
            "Add",
            &table(5),
            &mut Form::new(),
            &mut Down,
            &mut Quiet,
            &opts,
        );
        match out {
            Outcome::Failed(s) => assert!(s.contains("at row 1 (C001)"), "{s}"),
            o => panic!("{o:?}"),
        }
        assert!(load_ledger(&path).is_empty());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn stops_when_the_app_closes_instead_of_wandering() {
        struct Gone;
        impl Desktop for Gone {
            fn read(&mut self) -> Screen {
                Screen::closed("customer_entry")
            }
            fn perform(&mut self, _: &Action, _: bool) -> Result<(), String> {
                panic!("nothing may be done in other apps")
            }
        }
        let out = run(
            "Add",
            &table(3),
            &mut Gone,
            &mut Typist { calls: 0 },
            &mut Quiet,
            &RowsOptions::default(),
        );
        match out {
            Outcome::Failed(s) => assert!(s.contains("not open any more before row 1"), "{s}"),
            o => panic!("{o:?}"),
        }
    }

    #[test]
    fn the_goal_approves_only_the_button_it_names() {
        let mut q = Quiet;
        let mut g = GoalApproves {
            inner: &mut q,
            goal: "Add each customer and press Save record".into(),
        };
        assert!(g.confirm("save C001", "Save record", "entry.exe"));
        assert!(
            !g.confirm("delete C001", "Delete", "entry.exe"),
            "Quiet says no"
        );
        assert!(!g.confirm("x", "Sa", "entry.exe"), "too short to count");
    }

    #[test]
    fn typed_but_not_saved_is_not_proof() {
        let mut form = Form::new();
        form.fields[0] = "C001".into();
        assert!(form.read().shown_outside_fields("C001").is_none());
        form.saved.push("C001 | x | y".into());
        assert!(form.read().shown_outside_fields("C001").is_some());
        assert!(
            form.read().shown_outside_fields("C00").is_none(),
            "whole words only"
        );
    }
}
