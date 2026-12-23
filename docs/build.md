# Build from source

## The Windows app

You need Windows 10 or 11, Python 3.10 (64-bit), Rust (stable) and the Visual Studio C++ Build Tools. With the Windows SDK, the
small text reader (`ReadImage.exe`) is built too.

```powershell
git clone https://github.com/AS-JANARTHANAN/viola-glide.git
cd viola-glide
py -3.10 -m venv .venv
.\.venv\Scripts\python -m pip install -r agent\requirements-app.txt
cd engine
powershell -ExecutionPolicy Bypass -File .\Build.ps1 -Setup -Python ..\.venv\Scripts\python.exe
```

The result is `engine\dist\ViolaSetup.exe`. The build takes only files that git knows, and stops if it finds something that looks like a key.
To put the phone app inside the setup, build it first.

## The phone app

Open the `phone` folder in Android Studio (Java 17, Android SDK 36) and run it, or choose **Build → Build APK**. Without your own signing key,
the release build is signed with Android's debug key. To use your own, set `VIOLA_KEYSTORE` to a file outside the repository with
`storeFile`, `storePassword`, `keyAlias` and `keyPassword`.

## Linux

An experimental version for the terminal, never yet run on a real Linux: [linux.md](linux.md).

## Tests

They run offline and need no key. All of them take about a minute:

```powershell
.\.venv\Scripts\python agent\run_tests.py
```

Only some: `agent\run_tests.py stay plan`.

For the Rust part: `cargo test --locked` in `engine`. `engine/tests` runs whole tasks on a made-up computer, so nothing on your screen moves.

Each test file has one subject and says it in its first line. A new one starts with `import testkit` (own folder, no key, no network).

## Before a release

`python engine/tools/release_check.py FOLDER` looks at the setup, the phone app and their checksums, at what is packed inside, and at the
repository itself: dead links, somebody's name in a path, files too big for GitHub.

## Where things are

| Folder | What |
|---|---|
| `agent/` | The brain in Python: planning, reading the screen, the phone link, voice, Blender and Resolve |
| `engine/src/` | The fast parts in Rust: reading windows (`reader/`), pictures of them (`eyes/`), the bar and the cursor (`overlay/`) |
| `engine/src/linux/` | The experimental Linux version, with its installer in `packaging/linux/` |
| `engine/desktop/` | The app's window and the setup, in C# |
| `phone/` | The Android app in Kotlin |
| `branding/` | Glide's logo |
