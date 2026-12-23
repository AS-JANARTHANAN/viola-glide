//! `viola report <log>`: turns a run's log into one HTML page, a receipt anyone can check. Each step shows
//! what was asked, the result, and what the screen showed as proof, so "done" is something to read, not
//! something to believe.

use serde_json::Value;

fn esc(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

fn text(v: &Value, k: &str) -> String {
    match v.get(k) {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        _ => String::new(),
    }
}

/// The HTML receipt for the log's lines (rows logs and long-task logs are both understood).
pub fn html(log: &str, title: &str) -> String {
    let entries: Vec<Value> = log
        .lines()
        .filter_map(|l| serde_json::from_str(l).ok())
        .collect();
    let rows_mode = entries.iter().any(|e| e.get("row").is_some());
    let count = |r: &str| entries.iter().filter(|e| text(e, "result") == r).count();
    let secs: f64 = entries
        .iter()
        .filter_map(|e| e.get("secs").and_then(Value::as_f64))
        .sum();
    let calls: u64 = entries
        .iter()
        .filter_map(|e| e.get("calls").and_then(Value::as_u64))
        .sum();
    let (done, there, failed, stopped) = (
        count("done"),
        count("already_there"),
        count("failed"),
        count("stopped") + count("needs_user"),
    );
    let mut s = String::new();
    s.push_str(&format!(
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{t}</title>\
<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><style>\
body{{font:15px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:1100px;padding:0 1rem;color:#1d1b20}}\
h1{{font-size:1.4rem;margin:0 0 .25rem}}.sum{{color:#555;margin:0 0 1.25rem}}\
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;vertical-align:top;padding:.45rem .6rem;border-bottom:1px solid #e6e1ea}}\
th{{font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;color:#6b6475}}\
td.n{{color:#6b6475;white-space:nowrap}}td.ev{{font-family:ui-monospace,Consolas,monospace;font-size:.85rem}}\
.done{{color:#1b7a3a;font-weight:600}}.already_there{{color:#5b4a9e;font-weight:600}}\
.failed,.stopped,.needs_user{{color:#b3261e;font-weight:600}}\
</style></head><body><h1>{t}</h1>",
        t = esc(title)
    ));
    let mut sum = format!("{} steps: {done} done", entries.len());
    if rows_mode {
        sum.push_str(&format!(", {there} already there (skipped, no duplicate)"));
    }
    sum.push_str(&format!(", {failed} failed"));
    if stopped > 0 {
        sum.push_str(&format!(", {stopped} stopped"));
    }
    sum.push_str(&format!(". {:.0} s", secs));
    if rows_mode {
        sum.push_str(&format!(", {calls} model calls"));
    }
    sum.push_str(
        ". Proof = what the screen showed afterwards, read by Viola's code, not the model's word.",
    );
    s.push_str(&format!("<p class=\"sum\">{}</p>", esc(&sum)));
    s.push_str(if rows_mode {
        "<table><tr><th>Row</th><th>Key</th><th>Result</th><th>Proof on screen</th><th>Time</th><th>Calls</th></tr>"
    } else {
        "<table><tr><th>Part</th><th>What</th><th>Result</th><th>Proof on screen</th><th>Model said</th><th>Time</th></tr>"
    });
    for e in &entries {
        let result = text(e, "result");
        let secs = e.get("secs").and_then(Value::as_f64).unwrap_or(0.0);
        if rows_mode {
            s.push_str(&format!(
                "<tr><td class=\"n\">{}</td><td>{}</td><td class=\"{r}\">{}</td><td class=\"ev\">{}</td><td class=\"n\">{secs:.1} s</td><td class=\"n\">{}</td></tr>",
                esc(&text(e, "row")),
                esc(&text(e, "key")),
                esc(&result.replace('_', " ")),
                esc(&text(e, "evidence")),
                esc(&text(e, "calls")),
                r = esc(&result),
            ));
        } else {
            s.push_str(&format!(
                "<tr><td class=\"n\">{}</td><td>{}</td><td class=\"{r}\">{}</td><td class=\"ev\">{}</td><td>{}</td><td class=\"n\">{secs:.1} s</td></tr>",
                esc(&text(e, "n")),
                esc(&text(e, "part")),
                esc(&result.replace('_', " ")),
                esc(&text(e, "evidence")),
                esc(&text(e, "detail")),
                r = esc(&result),
            ));
        }
    }
    s.push_str("</table></body></html>\n");
    s
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_rows_log_becomes_a_receipt_with_proof_and_totals() {
        let log = r#"{"row":1,"key":"C001","result":"done","evidence":"5 [item] C001 | Asha <x>","secs":2.0,"calls":1}
{"row":2,"key":"C002","result":"already_there","evidence":"5 [item] C002 | Ravi","secs":0.1,"calls":0}
not json
{"row":3,"key":"C003","result":"failed","evidence":"Amount must be a number","secs":9.0,"calls":2}"#;
        let h = html(log, "Customers");
        assert!(h.contains("3 steps: 1 done, 1 already there (skipped, no duplicate), 1 failed"));
        assert!(h.contains("3 model calls"));
        assert!(h.contains("C001 | Asha &lt;x&gt;"), "escaped");
        assert!(h.contains("class=\"failed\""));
    }

    #[test]
    fn a_long_task_log_shows_the_models_claim_beside_the_proof() {
        let log = r#"{"n":1,"part":"Answer Q1","done_when":"Q2","result":"done","detail":"picked 6","secs":3.0,"evidence":"new on screen: Question 2 of 10"}"#;
        let h = html(log, "Quiz");
        assert!(h.contains("Model said"));
        assert!(h.contains("new on screen: Question 2 of 10"));
        assert!(h.contains("picked 6"));
    }
}
