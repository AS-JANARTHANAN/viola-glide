# Third-party notices

## Freefall

Viola takes ideas and adapted code from [Freefall](https://github.com/walidboulanouar/freefall), an open-source
voice and screen agent, under its MIT licence. What came from it:

- Several actions in one model reply, each checked against the fresh screen before it runs, the rest dropped
  when the screen no longer fits (Freefall's line-by-line commands and stale-plan check) — `src/agent.rs`.
- Low-level keyboard and mouse hooks for Esc twice and for noticing the user take over, which never swallow
  input and stop everything if they fail — `src/hooks.rs` (adapted from `clients/windows/src/hooks.rs`).
- Instant commands with no model call ("scroll down", "next tab", "press enter", "open notepad"), exact
  phrasings only, browser shortcuts only in a browser — `src/instant.rs` (adapted from `src/freefall/instant.py`).

```
MIT License

Copyright (c) 2026 Freefall contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Speech on the PC (fetched only when the user asks for it)

- **Parakeet TDT 0.6B v3** by NVIDIA, CC BY 4.0, https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3; made smaller (int8) for sherpa-onnx by its authors.
- **sherpa-onnx** 2.0.4 by the k2-fsa project, Apache 2.0, https://github.com/k2-fsa/sherpa-onnx
- **ONNX Runtime** by Microsoft, MIT, https://github.com/microsoft/onnxruntime

## Inside the Windows setup

The setup brings its own copy of **Python 3.10** (PSF License) with these packages. Each one's full licence text is in its `dist-info` folder
under `python\Lib\site-packages`.

| Licence | Packages |
|---|---|
| MIT or MIT-0 or MIT-CMU | anyio, cffi, comtypes, exceptiongroup, h11, Pillow |
| BSD | httpcore, httpx, idna, pycparser, pypdf, python-dotenv, segno, websockets |
| Apache 2.0 | cryptography (or BSD), uiautomation |
| MPL 2.0 | certifi, unchanged: https://github.com/certifi/python-certifi |
| PSF 2.0 | typing_extensions |

It also brings Microsoft's Visual C++ runtime file `vcruntime140.dll`.

**The engine (`viola.exe`)** is built with Rust libraries under MIT, Apache 2.0, BSD, ISC, Zlib, Unicode 3.0, CC0 and CDLA-Permissive 2.0. The exact list and
versions are in `engine/Cargo.lock`; among them are regex, serde, ureq, rustls, ring, aws-lc, windows and uiautomation. `jpeg-encoder` is based in
part on the work of the Independent JPEG Group.

## Inside the phone app

OkHttp and Okio (Square), ZXing and zxing-android-embedded, the Kotlin standard library and AndroidX, all under Apache 2.0.
