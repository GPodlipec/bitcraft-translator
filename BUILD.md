# Building the Windows app

This packages the app with [PyInstaller](https://pyinstaller.org/) so end users can run it without installing Python. The result is a **folder** (not a single "standalone .exe" file - see "Why `--onedir`, not `--onefile`" below for why that changed), which you zip up and share as one download.

The app's current version lives in `src/version.py` (`APP_VERSION`), shown in the main window's title bar. Bump it there when you cut a new release, and add a matching entry to `CHANGELOG.md`.

## One-time prerequisite fixes already made

- `ocr/multi_recognizer.py` stores downloaded OCR models under `%LOCALAPPDATA%\BitCraftTranslator\ocr_models` instead of a path relative to the script file, so they download once and persist across runs regardless of how the app is packaged.

- `capture/window_capture.py` runs the actual screen capture (`capture/capture_worker.py`) in a separate OS process (required - see the comment block at the top of `window_capture.py` for why). In a normal `python src/main.py` run this works by launching `python.exe capture_worker.py <args>`, but a PyInstaller-packaged `.exe` has no bundled `python.exe` to point at a loose `.py` file (it isn't one - it's packaged as bytecode), and `sys.executable` there points at the `.exe` itself. Without a fix, that line would have just launched a second full copy of the app's GUI instead of the capture worker, leaving the first copy stuck waiting forever - **this was actually hit and fixed after the first real `.exe` test build** (see `CHANGELOG.md`). The fix: when frozen (`getattr(sys, "frozen", False)`), `window_capture.py` re-invokes the same `.exe` with a `--capture-worker` flag, and `main.py` intercepts that flag before touching Qt and dispatches straight to `capture_worker.main()`.

- **`--onedir`, not `--onefile`** (see "Why `--onedir`" below) - this was also a real, tested-and-hit problem, not a preemptive guess: the first packaged build used `--onefile` and translation worked but felt slow/laggy compared to running from source. Root cause - `--onefile` re-extracts the entire multi-hundred-MB bundle into a fresh temp folder on *every single launch* of the `.exe`, and the capture-worker mechanism above re-launches this same `.exe` roughly every 3 seconds while translating, so that extraction cost was being paid over and over during normal use, not just once at startup.

- **`assets/splash.png` + `--splash`** (see "Startup splash screen" below) - added because the first packaged build had a genuinely confusing 10-15 second silent wait after double-clicking the `.exe`, with zero on-screen feedback that anything was happening.

## Build steps

From inside your activated `.venv` (the same one you use to run `python src/main.py`):

```powershell
pip install pyinstaller

pyinstaller --noconfirm --onedir --windowed `
  --name "BitCraftTranslator" `
  --splash "assets/splash.png" `
  --collect-all rapidocr_onnxruntime `
  --collect-all onnxruntime `
  --collect-all PySide6 `
  --collect-all windows_capture `
  --collect-all py3langid `
  src/main.py
```

The `--collect-all rapidocr_onnxruntime`/`--collect-all onnxruntime` flags are there because these packages bundle non-Python data files (default detection/classification models, a `config.yaml`) that PyInstaller won't discover automatically - without this, the packaged app would likely crash on startup with a "file not found" error the moment it tries to load the OCR engine. `--collect-all windows_capture` is there for the same kind of reason - it's a small, less common Rust-based package, and `main.py` now imports it indirectly (via `capture_worker.py`) only inside a branch (the `--capture-worker` dispatch), which PyInstaller's static analysis should still catch, but `--collect-all` is added defensively so a native-binary detection miss doesn't silently break screen capture. `--collect-all py3langid` (added in v1.0.1, for the "[source language]" label next to translated lines) is there for the SAME reason as the OCR packages above - it ships its own bundled language-detection model file as package data, which PyInstaller would otherwise miss, crashing the app the first time it tries to detect a source language.

The result is a **folder**, `dist/BitCraftTranslator/`, containing `BitCraftTranslator.exe` plus all its dependencies alongside it. To hand it to someone else, **zip the whole `dist/BitCraftTranslator/` folder** (right-click it in Explorer -> Send to -> Compressed (zipped) folder) and share that one `.zip` - the end user extracts it once, then runs `BitCraftTranslator.exe` from inside the extracted folder. The `.exe` will NOT work if copied out on its own - it needs the rest of the folder next to it.

## Why `--onedir`, not `--onefile`

`--onefile` bundles everything into a single `.exe`, which sounds like the more convenient thing to hand someone - but it works by re-extracting its entire contents into a fresh temp folder (`%TEMP%\_MEIxxxxxx`) on *every single launch*, then deleting it on exit. For a one-time app start, that's merely a slow launch. For this app specifically, it's worse: the capture-worker mechanism (see above) re-launches the *same* `.exe` as a subprocess roughly every 3 seconds while translation is running, which means that same multi-hundred-MB extraction was being repeated every single capture cycle - this is almost certainly why translation "felt slow/laggy" in the first `--onefile` test build. `--onedir` ships all the files already unpacked in a folder, so every launch (the main app AND every capture-worker relaunch) just loads an already-extracted `.exe` and DLLs directly, the same as any normal installed Windows application - no repeated extraction tax. The only real cost is that distribution is "a folder to unzip once" instead of "one file", which is a small, standard, one-time step for whoever downloads it.

## Startup splash screen

`assets/splash.png` (checked into the repo) is shown by PyInstaller's built-in `--splash` mechanism almost immediately when `BitCraftTranslator.exe` is launched - before the app's own Python code even starts running - and stays on screen until `main.py` explicitly closes it (right before the main window appears), covering the PySide6/onnxruntime import time that's still there even with `--onedir`. `main.py`'s capture-worker dispatch also closes it as its very first action, since the bootloader shows the splash on *every* launch of the `.exe`, including the repeated `--capture-worker` relaunches - with `--onedir` those relaunches are fast, so this keeps any splash flash on those imperceptible rather than a visible flicker every ~3 seconds.

To update the splash image (e.g. after bumping the version), run `python build_splash.py` from the project root (same `.venv`, Pillow already available via the OCR dependencies) - it regenerates `assets/splash.png` (480x270) from the current `APP_VERSION` in `src/version.py`, then rebuild. No code changes needed unless the message/logic itself should change (see `_close_splash_screen()` in `main.py`).

## What to check on a test run

1. Does it launch at all (no missing-module/missing-file crash on startup)?
2. Does the splash screen appear quickly, and does the main window replace it within a few seconds (not 10-15)?
3. Does OCR model loading work the first time (needs internet - it'll download the extra Latin/Cyrillic models into `%LOCALAPPDATA%\BitCraftTranslator\ocr_models`)?
4. Close it and run it again - does it skip re-downloading the models this time (confirms the persistent-path fix works)?
5. Does window capture / area selection / translation all still work, and does translation now feel as responsive as running from source (not laggy)?
6. Does the window title show the correct version (`BitCraft Translator v1.0.0` - or whatever `APP_VERSION` currently is)?

If step 1 fails, the error message will usually name the missing package - add it via another `--collect-all <package>` (or `--hidden-import <module>` for a single missing module) and rebuild. Send me the exact error text and I'll adjust the command.

## Distribution size note

Expect the unpacked folder to be large (PySide6 + onnxruntime bundled) - likely several hundred MB, similar to before, just as loose files instead of one archive. The OCR models (downloaded separately on first run, not bundled) add a few hundred MB more in `%LOCALAPPDATA%`. This is normal for this kind of app; there's no realistic way to make it small given the dependencies involved.

## Why this has to be built on Windows, by you

PyInstaller packages the interpreter, installed packages, and native
extensions (PySide6's Qt binaries, onnxruntime's DLLs, `pywin32`,
`windows-capture`) exactly as they exist in the environment it runs in -
it does not cross-compile. Building on Linux (or any environment other
than your own Windows `.venv`) would either fail outright or produce a
build that references the wrong native binaries and crashes on another
Windows machine. That's why this has to be run from your own machine,
inside the same venv you already use to run the app from source - it is
the only environment guaranteed to have the exact working set of native
dependencies your build needs.
