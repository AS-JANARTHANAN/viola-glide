//! A table with one task for each row: how the file is read, and what a wrong file gets as an answer.
use viola_agent::rows::{row_goal, Table};

#[test]
fn commas_and_quotes_in_a_value() {
    let t = Table::parse("\u{feff}Name, Note\n\"Rao, Asha\",\"says \"\"hi\"\"\"\n\n Ravi , \n").unwrap();
    assert_eq!(t.headers, ["Name", "Note"]);
    assert_eq!(t.rows, [["Rao, Asha", "says \"hi\""], ["Ravi", ""]]);
}

#[test]
fn a_wrong_file_is_explained() {
    for (text, said) in [("", "empty"), (",,\n1,2,3", "name the columns"), ("Name\n", "no rows"), ("A,B\n1,2\n1,2,3", "Row 2 has 3 values")] {
        let e = Table::parse(text).unwrap_err();
        assert!(e.contains(said), "{e}");
    }
    assert!(Table::load(std::path::Path::new("no/such/file.csv")).unwrap_err().starts_with("Can't read"));
}

#[test]
fn a_row_becomes_a_task() {
    let words = |s: &str| s.split(',').map(String::from).collect::<Vec<_>>();
    let goal = row_goal("press Save record", &words("Name,City"), &words("Asha,Salem"), None);
    assert!(goal.contains("Your part: press Save record") && goal.contains("  Name: Asha\n  City: Salem\n"));
    assert!(!goal.contains("last try"));
    assert!(row_goal("x", &[], &[], Some("Name is empty")).contains("The last try didn't save it: Name is empty."));
}
