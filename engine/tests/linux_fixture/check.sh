#!/bin/sh
# Checks the real program on a real X11 display with a small GTK window. Give it an empty display of its own, because
# it opens windows and presses keys:
#   xvfb-run -a dbus-run-session -- sh engine/tests/linux_fixture/check.sh engine/target/release/viola
set -eu
viola=$1
here=$(cd "$(dirname "$0")" && pwd)
started=
trap 'for p in $started; do kill "$p" 2>/dev/null || true; done' EXIT
openbox & started="$started $!"
python3 "$here/shopping_window.py" & started="$started $!"
python3 "$here/scripted_model.py" 8123 & started="$started $!"

fail() {
    echo "FAILED: $1"
    "$viola" doctor || true
    "$viola" windows || true
    "$viola" read || true
    exit 1
}
sees() { "$viola" read --in shopping 2>/dev/null | grep -q -e "$1"; }
act() { "$viola" act "$1" --in shopping; }

tries=0
until sees '\[button\] Add'; do
    tries=$((tries + 1))
    [ "$tries" -lt 30 ] || fail "the window can't be read"
    sleep 1
done
"$viola" doctor || fail "doctor"
if sees 'hunter2'; then fail "the password was read"; fi
act '{"action":"type","name":"Item","text":"eggs"}' || fail "typing"
act '{"action":"tap","name":"Add"}' || fail "pressing a button"
sees 'Items: eggs' || fail "the list doesn't show what was added"
if act '{"action":"tap","name":"Delete all"}'; then fail "deleted without a yes"; fi
sees 'Items: eggs' || fail "something was deleted"
VIOLA_PROVIDER=custom VIOLA_BASE_URL=http://127.0.0.1:8123/v1 VIOLA_MODEL=scripted \
    "$viola" run "put milk on the shopping list" --in shopping || fail "the task"
sees 'Items: eggs milk' || fail "the task didn't add milk"
echo "All checks passed on a real display."
