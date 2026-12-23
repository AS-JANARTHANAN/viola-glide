# Rules for coding agents working in this repository

Viola Glide uses the user's real Windows and Android apps for them. Read [docs/build.md](docs/build.md) for the layout and the tests.

1. **No secrets, no personal data** in any file. Use placeholders such as `YOUR_GEMINI_KEY` and `you@example.com`. `gitleaks dir . --config .gitleaks.toml` must find nothing.
2. **Tests run offline, with no keys.** Fake every network call. Never use a real provider, phone or account in a test.
3. **Set `VIOLA_SCREEN_JOBS=0` and `VIOLA_LISTEN=0`** when you run tests, so nothing touches the user's screen or microphone.
4. **Safety stays on.** Don't weaken the questions before sending, deleting, posting or installing, the hidden private windows, or the check for an
   outdated screen (`Reader.fresh` in `agent/laptop_screen.py`).
5. **Install nothing globally,** and don't commit or push unless you are asked to.
6. **Style:** Python 3.10, standard library first, short functions, a one-line docstring, plain English.

At the end say what you changed, how you tested it, and what you couldn't test.
