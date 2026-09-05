# BitCraft Translator

Real-time OCR + translation overlay for [BitCraft Online](https://bitcraftonline.com) chat. It watches your chat area on screen, reads new lines with OCR, translates them, and shows the translation either directly over the chat (as a click-through overlay) or in a separate window next to the game.

> **Unofficial fan project.** Not affiliated with, authorized, maintained, sponsored, or endorsed by Clockwork Labs, the creators of BitCraft Online. It works purely by reading pixels on your own screen (no memory reading, no network interception, no interaction with the game client) and displaying a translation on top - it does not modify the game or affect other players. Use at your own risk; see [Known limitations](#known-limitations) below.

## Features

- Select any on-screen chat area once - the app watches it continuously.
- Multi-script OCR (Latin, Serbian Latin diacritics, and Cyrillic) so it reads chat regardless of the alphabet players use.
- Translate to any language supported by Google Translate.
- Two display modes:
  - **Overlay** - translation appears directly on top of the game's chat, in the original message color, click-through (doesn't block mouse/keyboard input to the game).
  - **Separate window** - a normal, scrollable window next to the game.
- Adjustable overlay background color and opacity (0-100%).
- **Write & Copy** - a separate section for translating your own outgoing messages: pick a target language, type your message, and the translation is copied straight to your clipboard, ready to paste into chat. Works independently of START/STOP, with its own target language and automatic detection of whatever language you typed in.
- Remembers your language, display mode, chat area, and overlay position/appearance between runs.
- After stopping an overlay session, a scrollable review window shows the full session history (useful for catching anything the overlay's live view scrolled past).

## Requirements

- **Windows 10/11** - this app is Windows-only (it uses `Windows.Graphics.Capture` and Win32 APIs to read the game window).
- Python 3.11 (recommended - matches what this project has been developed/tested against).
- An internet connection the first time you run it (to download OCR models and to reach the translation service).

## Installation (from source)

```powershell
git clone <repo-url>
cd "BitCraft Translator"
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python src/main.py
```

The first run downloads three OCR models (~a few hundred MB total) into an `ocr_models/` folder next to the source - this only happens once.

## Usage

1. Start BitCraft and open it in windowed or borderless-windowed mode.
2. Run the app (`python src/main.py`).
3. Pick your target language.
4. Click **Select Chat Area** and drag a box around the game's chat panel.
5. Pick **Overlay** (translation appears directly over the chat) or **Separate window**.
6. Click **START**. Click **STOP** when you're done.

### Writing your own messages ("Write & Copy")

Independent of the steps above, the **Write & Copy** section below the main controls lets you translate messages you want to *send*: pick the language to translate into, type your message, then press **Enter** (or click **Translate & Copy**). The app detects the language you typed in automatically and copies the translated text to your clipboard, ready to paste (**Ctrl+V**) into the game's chat. This works whether or not a translation session (START/STOP) is currently running.

## Known limitations

This is a hobby project, tested primarily on one machine/setup. Please read this before relying on it:

- **Occasional OCR misreads.** A chat line is sometimes read slightly differently across two capture cycles, which can show up as a near-duplicate or a garbled line. This is an inherent tradeoff of screen-reading + OCR, not something the app can fully eliminate without risking silently dropping genuinely different messages.
- **Occasional missed lines.** Very short or unusually styled messages can occasionally be missed by OCR entirely.
- **Performance impact.** OCR runs periodically in the background and briefly uses CPU each cycle - on some machines this can cause minor, brief stutter in the game. Thread usage is capped to reduce this, but it isn't eliminated.
- **Fixed capture area.** If the game window moves or resizes after you select the chat area, click STOP, re-select the area, and START again.
- **Translation service.** Translation (both incoming chat and Write & Copy) goes through [`deep-translator`](https://github.com/nidhaloff/deep-translator)'s unofficial wrapper around Google Translate's web service - not the paid, official Google Cloud Translation API. It can occasionally fail or be rate-limited (the app retries automatically a few times before giving up on a line); please don't rely on this for anything beyond casual chat translation.

## License

See [LICENSE](LICENSE) for this project's own code. Third-party components keep their own licenses:

- OCR models are downloaded at runtime from the [`monkt/paddleocr-onnx`](https://huggingface.co/monkt/paddleocr-onnx) HuggingFace repository, under that repository's own license.
- `deep-translator`, `rapidocr_onnxruntime`, `PySide6`, and other dependencies listed in `requirements.txt` are separate open-source projects under their own licenses.
