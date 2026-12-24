<p align="center"><img src="branding/glide/glide_on_dark_256.png" width="96" alt="Glide logo"></p>
<h1 align="center">Viola Glide</h1>
<p align="center"><b>Say or type a task once, and Glide does the clicking and typing in your real Windows and Android apps, with your own AI key.</b></p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-8b5cf6"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-8b5cf6">
  <img alt="Android 8 or newer" src="https://img.shields.io/badge/Android-8%2B-8b5cf6">
  <img alt="Status: beta" src="https://img.shields.io/badge/status-beta-f5c26b">
</p>

![Glide builds a dragon in Blender, puts it on a castle, and grades a clip in DaVinci Resolve](docs/media/demo.gif)

<p align="center"><a href="docs/media/demo.mp4">Watch the demo in full quality</a> (22 seconds, no sound). Sped-up parts say so.</p>

**Viola** is the app. **Glide** is the part of it that uses your screen. It is an open-source computer-use agent, for people who
want something like ChatGPT's Skydive with their own key and with their phone included. It is a beta: expect rough edges.

## Quick install

1. Download `ViolaSetup.exe` from [Releases](../../releases) and run it. No administrator rights are needed.
2. Enter your name and paste one free key, from [Google AI Studio](https://aistudio.google.com/apikey) or [Groq](https://console.groq.com/keys).
3. Press **Start Glide** and say: *"Open Chrome and go to my downloads."*

For the phone, install `Viola-phone.apk` from the same page, then press **Connect a phone** on the PC and scan the code.

> The setup isn't code-signed yet, so Windows may show "Windows protected your PC". Compare the file with `SHA256SUMS.txt` on the
> release page, then choose **More info → Run anyway**. The [install guide](docs/install.md) has every step.

## What it does

- **Works in your real apps.** It reads the names of buttons and fields first. When a program has none, it looks at a picture.
- **Goes beyond "open this".** It builds and animates scenes in Blender, edits and grades in DaVinci Resolve, and starts video projects on the phone.
- **Listens and types.** Talk while the bar says *Listening*, or touch the bar and type. English and Tamil.
- **PC and phone together.** They talk directly over your own Wi-Fi, encrypted.
- **Simple commands need no AI.** "Scroll down", "stop" or "open Chrome" run at once.
- **You stay in charge.** It asks before it presses a button that sends, deletes, posts or installs, on the PC and on the phone. **Esc twice** stops everything.

## Which AI it uses

| You have | Tasks | Voice |
|---|---|---|
| Google Gemini key (free or paid) | yes | yes |
| Groq key (free) | yes | yes |
| OpenAI key (paid) | yes | yes |
| ChatGPT plan | yes, best for bigger tasks | add a free Gemini or Groq key |
| Anthropic or OpenRouter key | yes | add a free Gemini or Groq key |
| Your own server (LM Studio and others) | yes, new and little tested | add a free Gemini or Groq key |
| Claude app | Claude uses Glide as its hands | in the Claude app |

Free keys have daily limits, and some are small. More in [Connect Claude, ChatGPT or your own server](docs/plans.md).

## Privacy and safety

- There is no Viola server and no Viola account. Chats, history and settings stay on your PC.
- While a task runs, the text of the window you work in, and sometimes a picture of the screen, go to **the AI provider you chose**.
- Your voice goes to that provider only while the bar says *Listening*. An optional speech model writes down English on your PC instead.
- It never pays and never types passwords, codes or card details.

It can still make mistakes. Watch it when the work matters. Details: [SECURITY.md](SECURITY.md).

## Guides

| Guide | For |
|---|---|
| [Install](docs/install.md) | PC, phone, updates, removing it, common problems |
| [Use](docs/use.md) | What to say, and how to stop it |
| [Connect Claude, ChatGPT or your own server](docs/plans.md) | Using a plan you already pay for, or your own AI server |
| [Linux](docs/linux.md) | An experimental version for the terminal, not yet tested on a real Linux |
| [Build from source](docs/build.md) | Making the setup and the phone app yourself |
| [Contribute](CONTRIBUTING.md) | Reporting problems and sending changes |

## About the dragon

You describe it, the AI chooses the shape, colours, sizes and camera, and Glide builds it in Blender step by step. Its own building tools
([`agent/blender_kit.py`](agent/blender_kit.py)) cover creatures, castles, skies, simple objects, materials, lighting, cameras and motion.
Creatures and castles come out the most detailed today; more kinds of models are planned.

## License

[MIT](LICENSE). Created by [AS-JANARTHANAN](https://github.com/AS-JANARTHANAN). The licences of the packages it comes with are in
[THIRD_PARTY_NOTICES](engine/THIRD_PARTY_NOTICES.md).

An independent project, not affiliated with OpenAI, Google, Anthropic, Groq, Meta, Blender or Blackmagic Design. Their names belong to them.
