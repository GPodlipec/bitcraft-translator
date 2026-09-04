"""
Test skript koji spaja SVE do sad izgradjene i potvrdjene delove u jednu
"pravu" (mada jos test) verziju: hvatanje preko window handle-a (WGC),
OCR (dual-language), dedup, vremenske oznake, i SADA prevod - prikazan u
ODVOJENOM prozoru pored igre (ne preko chat-a - to je "overlay" opcija za
kasnije, dogovoreno u razgovoru).

ARHITEKTONSKA PROMENA U ODNOSU NA watcher_test.py: watcher_test.py radi
u obicnoj Python petlji (while True + time.sleep) jer samo ispisuje u
konzolu - Qt prozor (AreaSelector) se koristi samo NA POCETKU, pa se
zatvori. Ovde imamo TRAJAN Qt prozor koji mora da ostane odziva (repaint,
klik na X, itd.) DOK program radi - zato se hvatanje+OCR+prevod sada
pokrece preko QTimer-a (svakih POLL_INTERVAL_SECONDS), a app.exec() na
kraju drzi Qt petlju aktivnu (blokira dok se prozor ne zatvori - to je
sada nacin da se program zaustavi, umesto CTRL+C).

Pre pokretanja instaliraj (ako vec nisi):
    pip install deep-translator

Pa pokreni:
    python src/tests/translation_window_test.py
"""

import difflib
import html
import os
import sys
from collections import Counter

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QTextBrowser

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from capture.window_capture import (
    CaptureFailedError,
    WindowNotFoundError,
    capture_region,
    find_window_by_title,
)
from gui.area_selector import AreaSelector
from ocr.multi_recognizer import MultiScriptOCR
from ocr.timestamp_tracker import TimestampTracker, compute_majority_hour
from translation.translator import ChatTranslator

WINDOW_TITLE = "bitcraft"
UPSCALE_FACTOR = 3
POLL_INTERVAL_SECONDS = 3

# Ciljni jezik prevoda - kasnije ce doci iz UI izbora jezika pri
# pokretanju aplikacije (dogovoreno u razgovoru: prevodi se sve sto NIJE
# na ovom jeziku).
TARGET_LANGUAGE = "sr"

# Isti prag/logika kao u watcher_test.py - vidi tamo detaljno objasnjenje
# zasto (dedup, vremenske oznake, "sumnjiv potpun promasaj").
MISMATCH_CONFIRM_COUNT = 2


# ---------------------------------------------------------------------------
# Boja teksta po redu - identicno kao u watcher_test.py/ocr_test.py.
# ---------------------------------------------------------------------------
def get_line_color(image_arr, box, quant=12, luminance_thresh=28):
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]

    x0 = max(int(min(xs)), 0)
    x1 = min(int(max(xs)), image_arr.shape[1])
    y0 = max(int(min(ys)), 0)
    y1 = min(int(max(ys)), image_arr.shape[0])

    crop = image_arr[y0:y1, x0:x1]
    if crop.size == 0:
        return None

    gray = crop[:, :, 0] * 0.299 + crop[:, :, 1] * 0.587 + crop[:, :, 2] * 0.114
    median_luminance = np.median(gray)

    mask = np.abs(gray - median_luminance) > luminance_thresh
    if mask.sum() < crop.shape[0] * crop.shape[1] * 0.01:
        mask = np.abs(gray - median_luminance) > (luminance_thresh / 2)

    if mask.sum() == 0:
        return None

    text_pixels = crop[mask]
    quantized = text_pixels // quant * quant
    keys = [tuple(p) for p in quantized]
    most_common_quant, _ = Counter(keys).most_common(1)[0]

    selection = np.all(quantized == np.array(most_common_quant), axis=1)
    r, g, b = text_pixels[selection].mean(axis=0).astype(int)

    return int(r), int(g), int(b)


def rgb_to_hex(rgb):
    if rgb is None:
        return "??????"
    r, g, b = rgb
    return f"{r:02x}{g:02x}{b:02x}"


# ---------------------------------------------------------------------------
# Dedup - identicno kao u watcher_test.py (vidi tamo detaljno objasnjenje).
# ---------------------------------------------------------------------------
def _similar(a, b, threshold=0.82):
    return difflib.SequenceMatcher(None, a, b).ratio() >= threshold


def find_new_start_index(previous_lines, current_lines, threshold=0.82):
    if not previous_lines:
        return 0

    max_overlap = min(len(previous_lines), len(current_lines))
    for overlap in range(max_overlap, 0, -1):
        prev_tail = previous_lines[-overlap:]
        curr_head = current_lines[:overlap]
        if all(_similar(p, c, threshold) for p, c in zip(prev_tail, curr_head)):
            return overlap

    return 0


class TranslationWindow(QMainWindow):
    """Prozor koji prikazuje preveden chat - svaki red u BOJI originalnog
    reda (ista boja koju smo ocitali sa ekrana), najnoviji na dnu."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("BitCraft - Prevod chata")
        self.resize(650, 750)

        self.text_view = QTextBrowser()
        self.text_view.setOpenExternalLinks(False)
        self.text_view.setStyleSheet("background-color: #1e1e1e; font-size: 13pt;")
        self.setCentralWidget(self.text_view)

    def append_line(self, hex_color, text):
        # html.escape sprecava da chat tekst (koji moze da sadrzi "<",
        # ">", "&") slucajno pokvari HTML formatiranje.
        safe_text = html.escape(text)
        self.text_view.append(f'<span style="color:#{hex_color};">{safe_text}</span>')


def main():
    app = QApplication(sys.argv)

    print("Otvori BitCraft i otvori chat.")

    found = find_window_by_title(WINDOW_TITLE)
    if found is None:
        print(f"Nije pronadjen prozor sa '{WINDOW_TITLE}' u naslovu - proveri da li je igra pokrenuta.")
        return
    hwnd, title = found
    print(f"Koristim prozor: {title!r} (hwnd={hwnd})")

    print("Zatamnice se ekran - prevuci misem preko chat oblasti. ESC za otkazivanje.")

    selector = AreaSelector()
    if selector.exec() != QDialog.Accepted or selector.selected_rect is None:
        print("Selekcija otkazana.")
        return

    rect = selector.selected_rect
    if rect.width() < 5 or rect.height() < 5:
        print("Oblast je premala - pokusaj ponovo i povuci veci pravougaonik.")
        return

    screen = QGuiApplication.screenAt(QPoint(rect.x(), rect.y())) or QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1.0

    x1 = round(rect.x() * dpr)
    y1 = round(rect.y() * dpr)
    width = round(rect.width() * dpr)
    height = round(rect.height() * dpr)
    phys_box = (x1, y1, x1 + width, y1 + height)

    print(f"Uhvacen region (fizicki pikseli): x={x1}, y={y1}, width={width}, height={height}")
    print(f"Prevod je pokrenut (osvezavanje na {POLL_INTERVAL_SECONDS}s). Zatvori prozor sa prevodom da zaustavis.")
    print("-----------------------------")

    window = TranslationWindow()
    window.show()

    engine = MultiScriptOCR()
    translator = ChatTranslator(target_language=TARGET_LANGUAGE)

    # Qt ne dozvoljava da promenljive iz main() budu "nonlocal" u
    # ugnjezdjenoj funkciji bez posebne najave - najjednostavnije je da
    # sve promenljivo stanje drzimo u recniku (state), umesto gomile
    # "nonlocal" izjava.
    state = {
        "tracker": TimestampTracker(),
        "previous_texts": [],
        "iteration": 0,
        "consecutive_mismatches": 0,
    }

    def poll():
        state["iteration"] += 1
        iteration = state["iteration"]

        try:
            screenshot = capture_region(hwnd, phys_box)
        except WindowNotFoundError:
            print("BitCraft prozor vise ne postoji (zatvorena igra?) - zaustavljam.")
            timer.stop()
            return
        except CaptureFailedError as exc:
            print(f"[greska hvatanja] {exc} - preskacem ovaj ciklus.")
            return

        big = screenshot.resize(
            (width * UPSCALE_FACTOR, height * UPSCALE_FACTOR),
            Image.LANCZOS,
        )
        big.save("chat_test_big.png")
        big_arr = np.array(big.convert("RGB"))

        result = engine.recognize("chat_test_big.png")
        if not result:
            return

        raw_texts = [text for box, text, score in result]
        colors = [get_line_color(big_arr, box) for box, text, score in result]

        if iteration == 1:
            state["tracker"] = TimestampTracker(compute_majority_hour(raw_texts[:5]))

        tracker = state["tracker"]
        fixed_texts = [tracker.fix_line(t) for t in raw_texts]

        start_index = find_new_start_index(state["previous_texts"], fixed_texts)
        total_mismatch = start_index == 0 and state["previous_texts"] and iteration > 1

        if total_mismatch and state["consecutive_mismatches"] < MISMATCH_CONFIRM_COUNT:
            state["consecutive_mismatches"] += 1
            return

        state["consecutive_mismatches"] = 0

        new_texts = fixed_texts[start_index:]
        new_colors = colors[start_index:]

        for color, text in zip(new_colors, new_texts):
            translated = translator.translate_line(text)
            hex_color = rgb_to_hex(color)
            css_color = hex_color if color is not None else "cccccc"

            tag = "" if iteration == 1 else "[NOVO] "
            print(f"#{hex_color}  {tag}{translated}")
            window.append_line(css_color, translated)

        state["previous_texts"] = fixed_texts

    timer = QTimer()
    timer.timeout.connect(poll)
    timer.start(POLL_INTERVAL_SECONDS * 1000)

    # Prvi poziv odmah - ne cekamo prvi ceo interval da vidimo pocetno
    # stanje chata.
    poll()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()