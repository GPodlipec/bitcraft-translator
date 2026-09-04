# Building a standalone .exe

This packages the app with [PyInstaller](https://pyinstaller.org/) so end users can run it without installing Python. **This has not been tested end-to-end yet** - PyInstaller + PySide6 + onnxruntime is a combination that commonly needs one or two rounds of fixing missing hidden imports/data files, so treat the first attempt as a first draft, not a guarantee.

The app's current version lives in `src/version.py` (`APP_VERSION`), shown in the main window's title bar. Bump it there when you cut a new release, and add a matching entry to `CHANGELOG.md`.

## One-time prerequisite fix already made

`ocr/multi_recognizer.py` now stores downloaded OCR models under `%LOCALAPPDATA%\BitCraftTranslator\ocr_models` instead of a path relative to the script file. This matters specifically for packaging: a PyInstaller "onefile" build extracts itself into a fresh temporary folder on every launch and deletes it on exit, so a path relative to the script would have forced a full model re-download (hundreds of MB from HuggingFace) on every single run of the packaged .exe. With this fix, the models download once and persist across runs, same as running from source.

## Build steps

From inside your activated `.venv` (the same one you use to run `python src/main.py`):

```powershell
pip install pyinstaller

pyinstaller --noconfirm --onefile --windowed `
  --name "BitCraftTranslator" `
  --collect-all rapidocr_onnxruntime `
  --collect-all onnxruntime `
  --collect-all PySide6 `
  src/main.py
```

The `--collect-all rapidocr_onnxruntime`/`--collect-all onnxruntime` flags are there because these packages bundle non-Python data files (default detection/classification models, a `config.yaml`) that PyInstaller won't discover automatically - without this, the packaged .exe would likely crash on startup with a "file not found" error the moment it tries to load the OCR engine.

The result is `dist/BitCraftTranslator.exe` - a single file you can hand to someone else.

## What to check on the first test run

1. Does it launch at all (no missing-module/missing-file crash on startup)?
2. Does OCR model loading work the first time (needs internet - it'll download the extra Latin/Cyrillic models into `%LOCALAPPDATA%\BitCraftTranslator\ocr_models`)?
3. Close it and run it again - does it skip re-downloading the models this time (confirms the persistent-path fix works)?
4. Does window capture / area selection / translation all still work the same as running from source?
5. Does the window title show the correct version (`BitCraft Translator v1.0.0`)?

If step 1 fails, the error message will usually name the missing package - add it via another `--collect-all <package>` (or `--hidden-import <module>` for a single missing module) and rebuild. Send me the exact error text and I'll adjust the command.

## Distribution size note

Expect the .exe itself to be large (PySide6 + onnxruntime bundled) - likely several hundred MB. The OCR models (downloaded separately on first run, not bundled in the .exe) add a few hundred MB more in `%LOCALAPPDATA%`. This is normal for this kind of app; there's no realistic way to make it small given the dependencies involved.

## Why this has to be built on Windows, by you

PyInstaller packages the interpreter, installed packages, and native
extensions (PySide6's Qt binaries, onnxruntime's DLLs, `pywin32`,
`windows-capture`) exactly as they exist in the environment it runs in -
it does not cross-compile. Building on Linux (or any environment other
than your own Windows `.venv`) would either fail outright or produce a
`.exe` that references the wrong native binaries and crashes on another
Windows machine. That's why this has to be run from your own machine,
inside the same venv you already use to run the app from source - it is
the only environment guaranteed to have the exact working set of native
dependencies your build needs.
