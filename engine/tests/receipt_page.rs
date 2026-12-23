//! The page that shows what a run did: every step with its proof, and nothing from the screen can break out of it.
use viola_agent::report::html;

const ROWS: &str = r#"{"row":1,"key":"A-1","result":"done","evidence":"3 [item] A-1","secs":2.5,"calls":3}
not a line of the log
{"row":2,"key":"A-2","result":"already_there","evidence":"4 [item] A-2","secs":0.5,"calls":0}
{"row":3,"key":"<b>A</b>","result":"failed","evidence":"\"quoted\" & <script>x</script>","secs":7,"calls":9}"#;

#[test]
fn the_numbers_add_up() {
    let page = html(ROWS, "Numbers");
    assert!(page.contains("3 steps: 1 done, 1 already there (skipped, no duplicate), 1 failed. 10 s, 12 model calls"), "{page}");
    assert!(page.starts_with("<!DOCTYPE html>") && page.trim_end().ends_with("</html>"));
}

#[test]
fn text_stays_text() {
    let page = html(ROWS, "a <i> title");
    assert!(!page.contains("<script>") && !page.contains("<b>A") && !page.contains("<i>"));
    assert!(page.contains("&lt;script&gt;"));
}

#[test]
fn an_empty_log() {
    assert!(html("", "Nothing").contains("0 steps: 0 done, 0 failed"));
}

#[test]
fn a_long_task() {
    let page = html("{\"n\":1,\"task\":\"open it\",\"result\":\"stopped\",\"secs\":1}", "Long");
    assert!(page.contains("1 stopped") && !page.contains("already there"));
}
