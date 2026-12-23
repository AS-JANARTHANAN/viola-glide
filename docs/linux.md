# Viola Glide on Linux (experimental, untested)

**Read this first.** The Linux version has never been compiled or run on a real Linux. It was written and tested on Windows, against a
made-up display server and a made-up app. Expect it to need fixes. Don't use it for anything important, and watch what it does.

It is a program for the terminal: you type a task, and Glide reads the window's buttons and fields, presses and types. It has no bar, no
voice and no phone link yet.

## What you need

- A 64-bit Linux desktop with an **X11 (Xorg)** session. On **Wayland**, which most new systems start by default, Viola stops with a message.
  Wayland doesn't let a program see other windows or your keys, so Glide couldn't hide private windows or notice Esc twice.
  To change it: sign out, press the small gear on the sign-in screen, and choose the session with "Xorg" or "X11" in its name.
  Some new systems no longer have one.
- The desktop's accessibility service, `at-spi2-core`. Most desktops have it already.
- `xdg-open` (package `xdg-utils`) for opening links and folders.
- One AI key, or [Ollama](https://ollama.com) on the same computer.

## Build and start it

There is no ready-made download. You build it once from the source.

1. Install a compiler. On Ubuntu, Debian or Mint, open a terminal and enter this. It asks for your password:

   ```sh
   sudo apt install build-essential cmake
   ```

2. Install Rust by following [rustup.rs](https://rustup.rs).
3. In the project's folder:

   ```sh
   cd engine
   cargo test --locked
   cargo build --release --locked
   ```

   The first line runs the tests. If one fails, please [report it](../../../issues) with the text it shows.
4. Check what Viola needs on this computer:

   ```sh
   ./target/release/viola doctor
   ```

   Every line except `links`, `ollama` and `note` has to say `ok`.
5. Give it your key for this terminal window, and a task. With a Gemini key:

   ```sh
   export GEMINI_API_KEY=your-key
   ./target/release/viola run "open the calculator" --provider gemini
   ```

   For Groq, OpenAI or OpenRouter use `GROQ_API_KEY`, `OPENAI_API_KEY` or `OPENROUTER_API_KEY` and that name after `--provider`.
   Apps that Viola starts don't get your keys.

## Put it in the app menu

This is optional. It copies Viola into your own folders and needs no administrator password. In the project's folder:

```sh
sh packaging/linux/install.sh
```

Then open the file `~/.config/viola/keys.env`, take away the `#` in front of the two lines for your provider, and put your key behind
the `=`. After that, start **Viola Glide** from the app menu: a terminal opens and asks what should be done.

To update, build again and run the same line. To remove it: `sh packaging/linux/install.sh --remove`. Your keys file stays.

## Commands

After installing, write `~/.local/bin/viola-glide` instead of `viola`: it also reads your keys file. Without installing, write
`./target/release/viola` in the `engine` folder.

| Command | What it does |
|---|---|
| `viola run "<task>"` | Does a task, one checked step at a time |
| `viola windows` | Lists the open windows and whether Viola may use them |
| `viola read` | Shows the window as the AI sees it. Add `--in firefox` for a certain app |
| `viola act '{"action":"tap","name":"Save"}'` | Does one step |
| `viola shot picture.jpg` | Saves a picture of the window. Whatever covers it is black |
| `viola doctor` | Checks what is missing |

## How it stays safe

- **Esc twice** stops everything. If your keys can't be watched, Viola doesn't start a task.
- When you press a key, click or scroll, it pauses, and looks again once you have been still for three seconds. Only moving the mouse
  doesn't pause it.
- It asks before anything that sends, deletes, buys or installs. It never pays and never types passwords.
- Terminals, code editors and system settings are off-limits. Password managers, sign-in pages and private browser windows are hidden:
  they are neither read nor pictured.
- Most buttons are pressed by asking the app itself, which works even when another window covers them. When a real mouse click is needed,
  Viola clicks only if the right window is under the pointer; if something covers the spot, it says so.
- It opens links, folders and documents, but no programs, scripts or installers.

## What doesn't work

- **Wayland**, and a screen on another computer (`ssh -X`).
- **Closing browser tabs.** Switching to a tab is there.
- **Volume, music keys, windows side by side, "previous window", opening a project.**
- **Apps that don't say what is in their window.** Some games, drawing programs and older apps show nothing to the accessibility service.
- **Chrome, Edge and other apps of that family** may show an empty page until they are started with `--force-renderer-accessibility`.
  Close the browser completely first.
- **Flatpak and Snap apps** run in a sandbox. When Viola can't tell for certain which program a window belongs to, it leaves it alone.

## What was tested, and what wasn't

Tested on Windows, in a simulation: the safety rules, choosing windows, reading an app, pressing, typing (also letters that aren't on
the keyboard), the yes before deleting, hidden windows, covered buttons, Esc twice, your own clicks, and whole tasks with prepared
answers instead of an AI. The simulated display server and accessibility service are strict about the documented formats, but they were
written by the same author as the program, so both can share a mistake.

The installer, the starter and the check script below were tried on Windows with stand-ins for the Linux programs.

Never compiled on Linux: anything. The lines that only exist on Linux are in `engine/src/linux/os.rs`: local sockets, your user number, the
one-task-at-a-time lock, and starting programs apart from the terminal.

Never tried with anything real: a display server, a window manager, the accessibility service, `/proc`, GTK, Qt, Firefox, Chrome or
LibreOffice.

`viola shot` may come out partly or fully black on a real desktop: invisible helper windows count as covering the app.

The first things to check on a real computer:

1. Does it compile, and do the tests pass?
2. Does `viola doctor` find the screen, the window list and the accessibility service?
3. Does `viola read` show the buttons of a text editor and of Firefox?
4. Does typing work, and does it stop at once when you press Esc twice or move to another window?
5. On a computer with `xvfb`, `openbox`, `at-spi2-core` and GTK for Python: does this pass? It opens a small test window on a screen of its
   own, so it doesn't touch yours. The job in `.github/workflows/linux.yml` does the same; it is started by hand under **Actions**.

   ```sh
   xvfb-run -a dbus-run-session -- sh engine/tests/linux_fixture/check.sh engine/target/release/viola
   ```

6. Do real clicks land in the right place, also in apps that draw their own title bar? Viola refuses to click when the app and the display
   server disagree about the window's size, so some of those apps may be refused.
