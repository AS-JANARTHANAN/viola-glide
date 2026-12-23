# Third-party notices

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
