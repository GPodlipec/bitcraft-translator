# Changelog

All notable changes to BitCraft Translator are documented in this file.

The format is loosely based on [Keep a Changelog](https://keepachangelog.com/),
and versioning follows a simple `MAJOR.MINOR.PATCH` scheme described in
`src/version.py`. This project does not have automated releases/CI - version
numbers and this file are updated by hand.

## [1.0.1] - 2026-09-06

First patch after the public v1.0.0 release, based on real feedback from
the first outside testers (not just pre-release testing on the
developer's own machine).

### Fixed

- **Startup could fail permanently on a genuinely fresh machine** (no
  OCR models downloaded yet), showing `Error loading OCR model -
  'NoneType' object has no attribute 'write'` and leaving START disabled
  with no way to recover short of reinstalling. Root cause: the app is
  packaged `--windowed` (no console - see `BUILD.md`), which makes
  `sys.stdout`/`sys.stderr` `None` at runtime - and the very first
  OCR-model download (via `huggingface_hub`) shows a `tqdm` progress bar
  that writes directly to `sys.stderr`, crashing the instant
  `None.write()` is called. This never surfaced during development
  because the developer's machine already had models cached locally
  (from running `python src/main.py`, where a real console exists) - it
  only appeared on a true first-run test on someone else's machine.
  Fixed at the source in `main.py`: `sys.stdout`/`sys.stderr` are now
  replaced with a no-op writer whenever they are `None`, before any
  other code runs - this protects every current and future
  `print()`/progress-bar call in the app, not just this one call site.
- **The "translation failed" notice appended to a line was hardcoded in
  Serbian**, regardless of the language the user was actually
  translating into - confusing for anyone using any other target
  language. It now first tries to translate that short notice into the
  user's actual target language (remembering the result per language,
  so the translation only ever has to happen once), falling back to
  English only until that attempt succeeds. The underlying technical
  error detail (the exact reason the translation failed) intentionally
  stays in English always, since it's a diagnostic detail aimed at
  reporting the problem, not natural language meant to be read. Applies
  to both the main incoming-chat translation and the "Write & Copy"
  feature.

### Documentation

- Documented the "Write & Copy" feature (translating your own outgoing
  messages to the clipboard) in `README.md` and `USER_MANUAL.pdf` - it
  existed since before the v1.0.0 release but was never actually
  written up anywhere.

## [1.0.0] - 2026-09-04

First public release. Everything up to this point was built and tuned
iteratively, directly against real play sessions, without a formal
version number - this entry marks the point where that process is
considered mature enough to actually hand to other players, with future
changes tracked as proper revisions below it instead of an
undifferentiated stream of edits.

This includes a round of pre-release testing against the first packaged
`.exe` builds specifically (not just running from source), which caught
and fixed three real, user-facing problems before anyone else ever saw a
release - see "Fixed during pre-release .exe testing" below.

### Core features

- Real-time OCR + translation of on-screen BitCraft chat: select a screen
  region once, the app watches it continuously for new lines.
- Multi-script OCR recognition (Latin, Serbian Latin diacritics, and
  Cyrillic) so it reads chat regardless of which alphabet a given player
  is typing in.
- Translation to any language supported by Google Translate (via
  `deep-translator`).
- Two display modes: a click-through **Overlay** drawn directly over the
  game's chat (matching the original message's color, non-blocking to
  mouse/keyboard input), and a **Separate window** next to the game.
- **Write & Copy**: a separate section for translating your own outgoing
  messages - type in your own language, pick a target language, and the
  translation is copied straight to the clipboard, ready to paste into
  chat. Works independently of START/STOP, with its own target language
  and automatic detection of whatever language you typed in.
- Adjustable overlay background color and opacity.
- Settings (language, display mode, chat area, overlay appearance)
  persisted between runs via `QSettings`.
- A scrollable session-history review window shown after STOP, so nothing
  the live overlay scrolled past is lost.
- Process priority tuned (`BELOW_NORMAL` on Windows) and OCR thread counts
  capped, to minimize stutter in the game while OCR runs in the background.

### Added in this release

- **Configurable translation font size.** A dropdown (Small / Medium /
  Large / Extra Large) controls the font size used to render translated
  text, applied consistently to both the Overlay and the Separate window
  (including the post-STOP history review window), and persisted between
  runs.
- **`src/version.py`** as the single source of truth for the app's version
  number, shown in the main window's title bar and title label.
- This changelog.
- `BUILD.md` with PyInstaller packaging instructions for producing a
  Windows `.exe`.
- **Startup splash screen** (`assets/splash.png`, shown via PyInstaller's
  `--splash` mechanism) so the `.exe` isn't silently unresponsive for
  10-15 seconds on first launch while PySide6/onnxruntime load.

### Fixed during pre-release .exe testing

Found and fixed by actually running the packaged `.exe` (not just
`python src/main.py`) before calling this release final:

- **Packaged `.exe` launched a duplicate, stuck GUI window instead of
  translating.** `capture/window_capture.py` runs screen capture in a
  separate OS process by re-invoking the running program with
  `capture_worker.py`'s path - this works when running from source
  (`python src/main.py`), but a frozen `.exe` has no `python.exe` to point
  at a loose `.py` file, so it was unintentionally launching a second,
  independent copy of the whole app instead. Fixed: when frozen
  (`getattr(sys, "frozen", False)`), it re-launches the same `.exe` with a
  `--capture-worker` flag, which `main.py` intercepts before touching
  Qt and dispatches straight to the capture worker.
- **Translation felt slow/laggy in the packaged `.exe`** (only after the
  fix above made translation work at all). Root cause: the build used
  PyInstaller's `--onefile` mode, which re-extracts the entire multi-
  hundred-MB bundle into a fresh temp folder on *every* launch - and the
  capture-worker mechanism above re-launches the `.exe` roughly every 3
  seconds while translating, so that extraction cost was being paid over
  and over during normal use. Fixed: switched packaging to `--onedir`,
  which ships pre-extracted files so every launch (including the repeated
  capture-worker relaunches) is effectively instant. See `BUILD.md`.
- **STOP could silently drop the last translated line from both the
  overlay and the post-STOP "Session History" review window**, even
  though the terminal clearly showed it translated successfully. Root
  cause: if STOP was clicked while a capture/OCR/translate cycle was
  already in flight in the background, the app immediately finalized the
  session (closed the overlay, built the Review window from whatever was
  captured *so far*, and invalidated the session's internal ID) - so when
  that already-running cycle finished moments later with a perfectly good
  translation, the app no longer recognized it as belonging to the
  current session and quietly discarded it. Fixed: STOP now waits for
  that last in-flight cycle to actually finish (briefly showing "Stopping
  (finishing current cycle)..." in the status bar in that case) before
  finalizing the session, so its result is always kept. Verified against
  real session logs (both a short and a much longer, busier one) by
  comparing every line the terminal printed as translated against the
  resulting Session History - full match, no drops, in either case.

### OCR misread corrections and gaming-abbreviation dictionary

A large and still-growing part of this project's practical accuracy comes
from `GAMING_ABBREVIATIONS`, `PASSTHROUGH_WORDS`, and `PASSTHROUGH_EMOTICONS`
in `src/translation/translator.py`, plus related fixes in
`src/utils/chat_processing.py`. These were built entirely from evidence in
real play-session logs: a systematic OCR "t read as f" misread pattern
(e.g. "fravelers" for "travelers", "fooltips"/"toolfips" for "tooltips"),
common chat abbreviations (`lol`, `lmk`, `kk`, `tbh`, `gtg`, `wc`, `wb`,
and many more), and emoticons/slang that Google Translate would otherwise
mistranslate if sent through as plain text (`8]`, `xD`, `:3`, `o7`, and
others).

Every individual correction was added only after being seen recur across
independent logs (or twice within the same message, for two distinct
corruptions of the same root word) - single, unconfirmed sightings were
deliberately left alone to avoid guessing. The full, detailed rationale
for each individual entry is kept as inline comments at its definition in
the source rather than duplicated here, since there are more than 40 such
entries/waves and re-stating each one in this file would drift out of
sync with the code. Notable dedicated fixes worth calling out specifically:

- An "isolated fair" rule that expands a standalone "fair" reaction to
  "fair enough" without touching "fair point", "that's fair", or "a fair
  price", where Google's translation is inconsistent.
- A transliteration-detection guard that catches cases where Google
  Translate returns the input transliterated rather than actually
  translated.
- Explicit exclusions for OCR-misread candidates that collide with real
  English words/slang (e.g. "af", "fold", "if", "fo", "thai", "fest",
  "ifs") - these are deliberately NOT auto-corrected even though they
  match the same misread shape as other entries, because doing so would
  break legitimate messages.

### Known limitations

See `README.md` for the full, current list (occasional OCR misreads,
occasional missed lines, minor performance impact, fixed capture area,
dependency on an unofficial Google Translate wrapper). None of these are
considered blockers for a 1.0 release - they are inherent tradeoffs of a
screen-reading OCR approach, not bugs expected to be "finished" at some
point.

## Future revisions

Changes going forward should be added above this line as new dated
`## [x.y.z] - YYYY-MM-DD` sections, following the version bump described
in `src/version.py`, instead of being folded silently into 1.0.0.
