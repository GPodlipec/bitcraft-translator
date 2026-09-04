import difflib
import os
import sys
import time
from collections import Counter

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog

# Isti razlog kao u ocr_test.py - "src" folder mora biti prvi u sys.path da
# bi import-i unutar projekta (npr. "gui...") radili bez obzira odakle se
# skripta pokrene.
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

# Hvatanje vise NE koristi ImageGrab.grab(bbox=...) (koje hvata "sta god
# trenutno vizuelno stoji" na odredjenim koordinatama EKRANA), nego
# capture_region() iz src/capture/window_capture.py - hvatanje DIREKTNO
# preko BitCraft prozora (hwnd), preko Windows.Graphics.Capture. Ovo je
# resenje za "jedan monitor" problem: kad budemo dodali prozor sa
# prevodom koji stoji BAS preko chat oblasti, ImageGrab bi uhvatio NAS
# SOPSTVENI prevod umesto originalne igre (petlja). capture_region "vidi
# kroz" sta god trenutno prekriva BitCraft prozor na ekranu - POTVRDJENO
# testom sa Notepad-om preko chat oblasti (vidi src/tests/wgc_capture_test.py
# za punu istoriju i dijagnostiku ovog resenja).
WINDOW_TITLE = "bitcraft"


UPSCALE_FACTOR = 3

# Koliko cesto (u sekundama) ponavljamo snimak + OCR. Ovo je prvi, grub
# pokusaj - ako se pokaze da je presporo/prebrzo za stvarnu upotrebu, lako
# je promeniti.
POLL_INTERVAL_SECONDS = 3

# Ispravka vremenskih oznaka (TimestampTracker, compute_majority_hour) je
# izdvojena u deljeni modul src/ocr/timestamp_tracker.py - koristi ga i
# ocr_test.py. Ideja: prvi snimak koristi compute_majority_hour SAMO na
# svojih prvih par redova (ne na CEO prvi snimak - i jedan snimak moze da
# obuhvati vise sati, videli smo to u ocr_test.py) da pouzdano odredi
# POCETNI referentni sat. Svaki sledeci snimak koristi taj isti
# TimestampTracker - on pamti poslednji poznati sat i azurira ga SAMO kad
# naidje na dosledan prelazak na naredni sat (npr. 09 -> 10), a ignorise
# "divlje" skokove (ocigledne OCR greske).

# ---------------------------------------------------------------------------
# Boja teksta po redu - identicno kao u ocr_test.py.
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
# Prepoznavanje NOVIH redova - poredimo prethodni snimak sa trenutnim i
# trazimo gde se oni preklapaju (chat se pomera na gore: stare poruke
# izlaze sa vrha, nove se dodaju na dno). Sve sto dolazi POSLE tog
# preklapanja je novo.
#
# NAPOMENA: ovo VISE NE poredi cele redove teksta tacno (exact match). U
# stvarnom testiranju se pokazalo da OCR za ISTI, nepromenjeni deo ekrana
# ume da vrati blago drugaciji tekst iz snimka u snimak (npr. slovo "0"
# umesto "O", ili pokoji izgubljeni/dodati znak), pa strogo poredjenje
# nikad ne bi prepoznalo "stari" red kao vec vidjen - sve bi se svaki put
# oznacavalo kao [NOVO]. Zato sada koristimo "meko" (fuzzy) poredjenje:
# dva reda se smatraju ISTIM ako su dovoljno slicna (SequenceMatcher.ratio
# >= threshold), a ne samo ako su bukvalno identicna.
#
# Umesto get_matching_blocks() (koji trazi tacna poklapanja), ovde rucno
# proveravamo "da li se poslednjih N redova prethodnog snimka poklapa
# (priblizno) sa prvih N redova trenutnog snimka", pocevsi od najveceg
# mogaceg preklapanja pa na dole - to odgovara ideji da se chat pomera
# nagore a novi redovi dodaju na dno.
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

    # Nema preklapanja sa krajem prethodnog snimka (npr. chat se pomerio
    # previse izmedju dva ciklusa) - bezbednije je da SVE tretiramo kao
    # novo, nego da nesto izgubimo.
    return 0


# NAPOMENA (dodato posle testa): kad find_new_start_index() ne nadje BAS
# NIKAKVO preklapanje (vrati 0), a prethodni snimak postoji i NIJE prvi
# ciklus, to je sumnjivo - chat se retko potpuno promeni za samo
# POLL_INTERVAL_SECONDS (3s). Cesce je to znak da je taj JEDAN snimak
# "pokvaren" (npr. neki UI element privremeno prekrio/izmesao se sa chat
# tekstom - videli smo ovo kad igrac aktivno pomera lik/kameru) nego da
# je sadrzaj STVARNO potpuno nov. Zato takav potpuni promasaj ne
# prihvatamo odmah kao "sve je novo" - cekamo da se ponovi
# MISMATCH_CONFIRM_COUNT puta ZAREDOM pre nego sto ga stvarno prihvatimo,
# i - kljucno - NE azuriramo previous_texts na osnovu sumnjivog snimka (da
# ne bismo "zatrovali" poredjenje za naredni ciklus istim lošim tekstom).
MISMATCH_CONFIRM_COUNT = 2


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
    dialog_result = selector.exec()

    if dialog_result != QDialog.Accepted or selector.selected_rect is None:
        print("Selekcija otkazana.")
        return

    rect = selector.selected_rect

    if rect.width() < 5 or rect.height() < 5:
        print("Oblast je premala - pokusaj ponovo i povuci veci pravougaonik.")
        return

    # AreaSelector (Qt) vraca selekciju u LOGICKIM pikselima, a
    # capture_region() (window_capture.py) radi u FIZICKIM ekranskim
    # pikselima (isti sistem koji koriste Windows/WGC) - devicePixelRatio
    # ekrana na kom je selekcija napravljena je faktor kojim to
    # pretvaramo (ista logika, iz istog razloga, kao u
    # src/tests/wgc_capture_test.py).
    screen = QGuiApplication.screenAt(QPoint(rect.x(), rect.y())) or QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1.0

    x1 = round(rect.x() * dpr)
    y1 = round(rect.y() * dpr)
    width = round(rect.width() * dpr)
    height = round(rect.height() * dpr)
    phys_box = (x1, y1, x1 + width, y1 + height)

    print(f"Uhvacen region (fizicki pikseli): x={x1}, y={y1}, width={width}, height={height}")
    print(f"Pracenje chata je pokrenuto (osvezavanje na {POLL_INTERVAL_SECONDS}s). Ctrl+C za zaustavljanje.")
    print("-----------------------------")

    engine = MultiScriptOCR()
    tracker = TimestampTracker()
    previous_texts = []
    iteration = 0
    consecutive_mismatches = 0

    try:
        while True:
            iteration += 1

            try:
                screenshot = capture_region(hwnd, phys_box)
            except WindowNotFoundError:
                print("BitCraft prozor vise ne postoji (zatvorena igra?) - zaustavljam.")
                break
            except CaptureFailedError as exc:
                print(f"[greska hvatanja] {exc} - preskacem ovaj ciklus.")
                time.sleep(POLL_INTERVAL_SECONDS)
                continue

            big = screenshot.resize(
                (width * UPSCALE_FACTOR, height * UPSCALE_FACTOR),
                Image.LANCZOS,
            )
            big.save("chat_test_big.png")
            big_arr = np.array(big.convert("RGB"))

            result = engine.recognize("chat_test_big.png")

            if result:
                raw_texts = [text for box, text, score in result]
                colors = [get_line_color(big_arr, box) for box, text, score in result]

                if iteration == 1:
                    # Prvi snimak: grupna analiza SAMO prvih par redova (ne
                    # celog snimka - vidi napomenu uz import gore) da
                    # pouzdano odredimo POCETNI referentni sat, pa njime
                    # "posejemo" tracker.
                    tracker = TimestampTracker(compute_majority_hour(raw_texts[:5]))

                fixed_texts = [tracker.fix_line(t) for t in raw_texts]

                start_index = find_new_start_index(previous_texts, fixed_texts)

                # Potpun promasaj (nikakvo preklapanje) posle prvog ciklusa
                # je sumnjiv - vidi napomenu uz MISMATCH_CONFIRM_COUNT gore.
                # Ne prihvatamo ga odmah - probamo ponovo par puta pre nego
                # sto poverujemo da je chat STVARNO potpuno drugaciji.
                total_mismatch = start_index == 0 and previous_texts and iteration > 1

                if total_mismatch and consecutive_mismatches < MISMATCH_CONFIRM_COUNT:
                    consecutive_mismatches += 1
                    time.sleep(POLL_INTERVAL_SECONDS)
                    continue

                consecutive_mismatches = 0

                new_texts = fixed_texts[start_index:]
                new_colors = colors[start_index:]

                if iteration == 1:
                    if new_texts:
                        print("[POCETNO STANJE]")
                        for color, text in zip(new_colors, new_texts):
                            print(f"#{rgb_to_hex(color)}  {text}")
                else:
                    for color, text in zip(new_colors, new_texts):
                        print(f"#{rgb_to_hex(color)}  [NOVO] {text}")

                previous_texts = fixed_texts

            time.sleep(POLL_INTERVAL_SECONDS)

    except KeyboardInterrupt:
        print("-----------------------------")
        print("Zaustavljeno.")


if __name__ == "__main__":
    main()