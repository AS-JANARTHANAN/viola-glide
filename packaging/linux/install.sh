#!/bin/sh
# Installs Viola Glide for the current user only, without root.
#   sh packaging/linux/install.sh            install (or update)
#   sh packaging/linux/install.sh --remove   take it away again; your keys file stays
set -eu

say() { printf '%s\n' "$*"; }
stop() { say "$*" >&2; exit 1; }

[ "$(uname -s)" = Linux ] || stop "This installs the Linux version. On Windows use ViolaSetup.exe."
[ "$(id -u)" != 0 ] || stop "Please run this as your normal user, without sudo."

from=$(cd "$(dirname "$0")" && pwd)
project=$(cd "$from/../.." && pwd)
bin="$HOME/.local/bin"
share="${XDG_DATA_HOME:-$HOME/.local/share}"
config="${XDG_CONFIG_HOME:-$HOME/.config}/viola"
menu="$share/applications/viola-glide.desktop"
icon="$share/icons/hicolor/256x256/apps/viola-glide.png"

if [ "${1:-}" = --remove ]; then
    rm -f "$bin/viola" "$bin/viola-glide" "$menu" "$icon"
    say "Removed. If you made a keys file, it is still here: $config/keys.env"
    exit 0
fi
[ "$#" -eq 0 ] || stop "Unknown option: $1"

# The app menu's file can't hold every character in a path.
case "$bin" in *[!A-Za-z0-9/._-]*) stop "The folder name $bin has unusual characters, which the app menu can't use." ;; esac

program="$project/engine/target/release/viola"
[ -f "$program" ] || stop "Build it first: (cd \"$project/engine\" && cargo build --release --locked)"

mkdir -p "$bin" "$share/applications" "$(dirname "$icon")" "$config"
chmod 700 "$config"
# A running program can't be overwritten, but it can be replaced.
cp "$program" "$bin/viola.new"
chmod 755 "$bin/viola.new"
mv -f "$bin/viola.new" "$bin/viola"
cp "$from/viola-glide" "$bin/viola-glide"
chmod 755 "$bin/viola-glide"
sed "s|@BIN@|$bin|" "$from/viola-glide.desktop" > "$menu"
cp "$project/branding/glide/glide_on_dark_256.png" "$icon"

if [ ! -e "$config/keys.env" ]; then
    (umask 077 && cat > "$config/keys.env") <<'KEYS'
# Your AI key for Viola Glide. Take away the # in front of the two lines you use, and put your key behind the =.
# This file is only for you: don't share it.
#VIOLA_PROVIDER=gemini
#GEMINI_API_KEY=

#VIOLA_PROVIDER=groq
#GROQ_API_KEY=
KEYS
fi

say "Installed. Next:"
say "  1. Put your AI key into $config/keys.env"
say "  2. Check the computer:   $bin/viola-glide doctor"
say "  3. Start Viola Glide from the app menu."
