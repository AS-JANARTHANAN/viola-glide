# Contributing

Thank you for helping. Small, clear steps are the most welcome.

## Report a problem or suggest something

Open an [issue](../../issues) and use the form. Say what you asked Glide to do, in which app, what happened, and your Windows or Android version.
**Never post an API key, a password, or a screenshot with private things in it.** Security problems go through [SECURITY.md](SECURITY.md), not an issue.

Reports like "in this app, this command does the wrong thing" help the most.

## Send a change

1. Talk about bigger changes in an issue first.
2. Fork the repository and set it up as in [docs/build.md](docs/build.md).
3. Keep one change per pull request, and touch only what it needs.
4. Add or extend a test. Tests run offline, with no key: fake every network call.
5. Run the tests: `python agent/run_tests.py`. Then check for secrets:

   ```bash
   gitleaks dir . --config .gitleaks.toml
   ```

6. In the pull request, say what changed, how you tested it, and what you couldn't test.

## Rules that stay

- **No secrets and no personal data** in files, tests or pictures: no keys, e-mail addresses, phone numbers, server addresses or real names.
- **Safety checks stay on:** the questions before sending, deleting, posting and installing; the hidden password, bank and private windows; the check
  that the screen is still the one the step was planned for.
- **No payments, no passwords, no codes.** Changes that make Glide do these aren't accepted. The same goes for getting around human checks (CAPTCHAs).

## Style

- Python 3.10, standard library first, short functions, plain names, and one line that says what a function does and why.
- Short, plain English in code and guides.

By contributing you agree that your work is under the [MIT License](LICENSE). Please also read the [Code of Conduct](CODE_OF_CONDUCT.md).
