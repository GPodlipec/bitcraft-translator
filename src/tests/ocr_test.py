import os
import sys
from collections import Counter

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog

# Kada se ovaj fajl pokrene direktno (python src/tests/ocr_test.py),
# Python u sys.path dodaje samo folder "src/tests", a ne "src".
# Zato "utils" (koji se nalazi u "src") ne moze da se nadje.
# Ova linija rucno dodaje "src" folder (jedan nivo iznad "tests") u sys.path.
# Koristimo insert(0, ...) umesto append(...) da bi nas "src" folder bio
# PRVI na listi za pretragu - ako neka instalirana biblioteka slucajno ima
# svoj modul/paket koji se takodje zove "utils", nas lokalni folder mora
# imati prednost, inace Python pronadje pogresan "utils".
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

# Hvatanje vise NE koristi ImageGrab.grab(bbox=...) - isto resenje kao u
# watcher_test.py (src/capture/window_capture.py), radi konzistentnosti:
# hvatanje DIREKTNO preko BitCraft prozora (hwnd), preko Windows.Graphics.
# Capture, umesto "sta god trenutno vizuelno stoji" na koordinatama
# EKRANA - vidi src/tests/wgc_capture_test.py za punu istoriju/dijagnostiku.
WINDOW_TITLE = "bitcraft"


# Chat tekst u igri je sitan i ispisan preko "sumovite" (providne) pozadine
# (voda, teren...), pa OCR ima malo kontrasta da radi. Testirao sam na tvom
# stvarnom screenshotu: samo uvecavanje slike pre OCR-a je drasticno
# poboljsalo citljivost teksta (kod runjeno sa Tesseract-om kao proba, isti
# princip vazi i za RapidOCR). Broj 3 znaci da sliku uvecavamo 3x pre OCR-a.
UPSCALE_FACTOR = 3


# Ispravka vremenskih oznaka (oblik "[HH.MM]" na pocetku reda) je
# izdvojena u deljeni modul src/ocr/timestamp_tracker.py - koristi ga i
# watcher_test.py. PRVA verzija ovoga je birala JEDAN "najcesci sat" za
# CEO snimak (glasanjem) - ispalo je da to puca kad jedan snimak
# obuhvata VISE razlicitih sati odjednom (npr. poruke od 10:43 do 12:35
# u istom snimku): najcesci sat bi "pregazio" i redove koji su vec bili
# TACNO procitani sa drugim satom. TimestampTracker to izbegava tako sto
# redove obradjuje REDOM (odozgo na dole) i sat menja samo na dosledan
# prelazak na naredni sat - vidi taj modul za detalje.


# BitCraft chat ima VISE boja u jednom redu (vreme, ime kanala, ime igraca,
# tekst poruke), ali RapidOCR prepoznaje ceo red kao JEDNU kutiju teksta.
# Zato za sada cuvamo samo JEDNU, najdominantniju boju po redu - obicno je
# to boja glavnog teksta poruke, jer zauzima najvise prostora u redu. Ovo je
# svesno pojednostavljenje za prvu verziju; kasnije, ako nam zatreba boja i
# za ime igraca posebno, mozemo da probamo da delimo kutiju po recima.
#
# Nacin na koji ovo radimo:
#   1. Iseca se deo uvecane slike koji odgovara kutiji teksta.
#   2. Racuna se "tipicna" (medijana) svetlina tog iseceka.
#   3. Pikseli koji se dosta razlikuju od te tipicne svetline se smatraju
#      "tekstom" (jer tekst uvek mora da ima kontrast da bi bio citljiv),
#      dok ostatak smatramo pozadinom.
#   4. Medju tim "tekst" pikselima trazimo najcesciju boju (posle grubog
#      zaokruzivanja, da bi se ivice/antialiasing grupisale zajedno).
# Ovo sam testirao na stvarnom screenshot-u koji si poslao i tacno je
# izdvojilo zelenu boju za obicne poruke i roze boju za Trade poruku.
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
        # ako smo prestrogi pa smo pronasli premalo piksela, popustimo prag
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
    # pikselima - devicePixelRatio ekrana na kom je selekcija napravljena
    # je faktor kojim to pretvaramo (ista logika kao u watcher_test.py).
    screen = QGuiApplication.screenAt(QPoint(rect.x(), rect.y())) or QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1.0

    x1 = round(rect.x() * dpr)
    y1 = round(rect.y() * dpr)
    width = round(rect.width() * dpr)
    height = round(rect.height() * dpr)
    phys_box = (x1, y1, x1 + width, y1 + height)

    print(f"Uhvacen region (fizicki pikseli): x={x1}, y={y1}, width={width}, height={height}")

    try:
        screenshot = capture_region(hwnd, phys_box)
    except WindowNotFoundError:
        print("BitCraft prozor vise ne postoji (zatvorena igra?).")
        return
    except CaptureFailedError as exc:
        print(f"[greska hvatanja] {exc}")
        return

    screenshot.save("chat_test.png")

    print("Screenshot sacuvan kao chat_test.png")

    # Uvecana verzija slike - samo za OCR, original ostaje netaknut da mozemo
    # da uporedimo.
    big = screenshot.resize(
        (width * UPSCALE_FACTOR, height * UPSCALE_FACTOR),
        Image.LANCZOS,
    )
    big.save("chat_test_big.png")

    # Numpy niz iste (uvecane) slike - koristimo ga da ocitamo boju piksela
    # unutar kutije koju RapidOCR vrati za svaki red teksta.
    big_arr = np.array(big.convert("RGB"))

    print("Sacuvana i uvecana verzija kao chat_test_big.png")
    print("Pokrecem OCR (tri prolaza - podrazumevani + 'latin' + 'cyrillic' model)...")

    # MultiScriptOCR pokrece RapidOCR u TRI prolaza (podrazumevani model +
    # "latin" model + "cyrillic" model) i spaja rezultate red-po-red:
    # cirilicna slova samo tamo gde ih "cyrillic" prolaz stvarno prepozna,
    # srpska latinicna slova (SDJCCZ/sdjccz) samo tamo gde ih "latin"
    # prolaz stvarno prepozna, inace podrazumevani (tacniji na engleskom)
    # rezultat. Prosirenje DualLanguageOCR-a (koji je radio samo prva dva
    # prolaza) - detaljno obrazlozenje: src/ocr/multi_recognizer.py i
    # src/ocr/dual_recognizer.py.
    engine = MultiScriptOCR()

    result = engine.recognize("chat_test_big.png")

    print("-----------------------------")

    if result:
        # Prvo pokupimo boje i "sirove" tekstove za sve redove.
        colors = [get_line_color(big_arr, box) for box, text, score in result]
        texts = [text for box, text, score in result]

        # TimestampTracker obradjuje redove REDOM (odozgo na dole) i sat
        # menja samo na dosledan prelazak na naredni sat - vidi
        # src/ocr/timestamp_tracker.py za objasnjenje zasto je ovo bolje
        # od "jedan najcesci sat za ceo snimak" (puca kad snimak
        # obuhvata vise sati odjednom).
        #
        # VAZNO: seed (pocetni sat) racunamo SAMO iz prvih par redova, ne
        # iz celog snimka - da izbegnemo TACNO onu istu zamku (da najcesci
        # sat u CELOM snimku "pregazi" prve redove koji pripadaju ranijem
        # satu). Testirano - sa seed-om iz celog snimka bi se ista greska
        # vratila.
        tracker = TimestampTracker(compute_majority_hour(texts[:5]))
        fixed_texts = [tracker.fix_line(t) for t in texts]

        for color, text in zip(colors, fixed_texts):
            print(f"#{rgb_to_hex(color)}  {text}")
    else:
        print("OCR nije prepoznao nikakav tekst.")

    print("-----------------------------")


if __name__ == "__main__":
    main()