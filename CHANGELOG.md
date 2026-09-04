# Changelog

All notable changes to BitCraft Translator are documented in this file.

The format is loosely based on [Keep a Changelog](https://keepachangelog.com/),
and versioning follows a simple `MAJOR.MINOR.PATCH` scheme described in
`src/version.py`. This project does not have automated releases/CI - version
numbers and this file are updated by hand.

## [1.0.0] - 2026-09-04

First tagged, stable release. Everything up to this point was built and
tuned iteratively, directly against real play sessions, without a formal
version number - this entry marks the point where that process is
considered mature enough to call "1.0", with future changes tracked as
proper revisions below it instead of an undifferentiated stream of edits.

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
  standalone Windows `.exe`.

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
