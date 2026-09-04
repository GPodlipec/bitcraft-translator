"""
Test skript: OCR u DVA PROLAZA na istom snimku, da bismo dobili i dobru
tacnost engleskog teksta I podrsku za srpska slova (SDJCCZ/sdjccz), bez
kompromisa.

Zasto dva prolaza - ukratko (vidi i latin_rec_test.py za detalje o samom
"latin" modelu):

    Test sa "latin" modelom (latin_rec_test.py) je pokazao da taj model
    ODLICNO hvata Š Č Ć Ž (Đ i dalje povremeno omane), ALI je primetno
    LOSIJI na obicnom engleskom tekstu nego podrazumevani model (npr.
    "wagon" -> "wgòn", "goodnight all" -> "goodnighf al]"). Posto ce
    engleski tekst biti daleko dominantniji u chatu, ne zelimo da
    zrtvujemo njegovu tacnost samo da bismo dobili dijakritike.

    Resenje: pokrenemo OBA modela na ISTOM snimku (Det/Cls su isti u oba
    prolaza, pa se redovi poklapaju 1-na-1 po poziciji). Za svaki red:
        - ako "latin" prolaz sadrzi bar jedno od ŠĐČĆŽ/šđčćž slova,
          koristimo NJEGOV rezultat (jedini nacin da uopste dobijemo ta
          slova - podrazumevani model ih nema u recniku, pa ih fizicki
          ne moze proizvesti),
        - inace koristimo rezultat PODRAZUMEVANOG modela (bolja opsta
          tacnost, bez rizika da unese "latin" model-ove greske).

    Cena: OCR sad traje ~2x duze po snimku (dva modela umesto jednog).
    Za sada (jednokratno testiranje) to nije problem - ako kasnije bude
    presporo za "real time" pracenje, moze se optimizovati (npr. drugi
    prolaz pokrenuti SAMO ako prvi prolaz "posumnja" da ima strano
    slovo, sto bi bio sledeci korak ako ovo bude potrebno).

Pre pokretanja, u aktiviranom venv-u treba da vec imas instalirano
(isto sto i za latin_rec_test.py):
    pip install huggingface_hub onnx

Pa pokreni:
    python src/tests/dual_rec_test.py
"""

import os
import sys
from collections import Counter

import numpy as np
import onnx
from huggingface_hub import hf_hub_download
from PIL import Image, ImageGrab
from PySide6.QtWidgets import QApplication, QDialog
from rapidocr_onnxruntime import RapidOCR

# Isti razlog kao u ostalim test skriptovima - "src" folder mora biti prvi
# u sys.path da bi import-i unutar projekta (npr. "gui...") radili bez
# obzira odakle se skripta pokrene.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gui.area_selector import AreaSelector

UPSCALE_FACTOR = 3

REPO_ID = "monkt/paddleocr-onnx"
REC_MODEL_FILENAME = "languages/latin/rec.onnx"
REC_DICT_FILENAME = "languages/latin/dict.txt"

MODELS_DIR = os.path.join(os.path.dirname(__file__), "..", "ocr_models")
PATCHED_MODEL_PATH = os.path.join(MODELS_DIR, "latin_rec_with_dict.onnx")

SERBIAN_DIACRITICS = set("šđčćžŠĐČĆŽ")

# Primenjujemo ovaj prag SAMI, POSLE spajanja rezultata - vidi objasnjenje
# uz poziv engine(...) niže (text_score=0.0) za razlog.
TEXT_SCORE_THRESHOLD = 0.5


def ensure_patched_latin_model():
    """Isto sto i u latin_rec_test.py - preuzima 'latin' model (ako vec
    nije preuzet/pripremljen) i u njega ugradjuje recnik karaktera kao
    ONNX metapodatak, da bi ga RapidOCR mogao koristiti bez ikakvog
    dodatnog parametra."""
    os.makedirs(MODELS_DIR, exist_ok=True)

    if os.path.exists(PATCHED_MODEL_PATH):
        print(f"Vec postoji spreman 'latin' model: {PATCHED_MODEL_PATH}")
        return PATCHED_MODEL_PATH

    print("Preuzimam 'latin' model i recnik karaktera (prvi put moze potrajati)...")
    rec_path = hf_hub_download(repo_id=REPO_ID, filename=REC_MODEL_FILENAME)
    dict_path = hf_hub_download(repo_id=REPO_ID, filename=REC_DICT_FILENAME)

    print("Ugradjujem recnik karaktera u model kao ONNX metapodatak...")
    with open(dict_path, "r", encoding="utf-8") as fh:
        dict_text = fh.read()

    model = onnx.load(rec_path)
    meta = model.metadata_props.add()
    meta.key = "character"
    meta.value = dict_text
    onnx.save(model, PATCHED_MODEL_PATH)

    print(f"Spreman 'latin' model: {PATCHED_MODEL_PATH}")
    return PATCHED_MODEL_PATH


# ---------------------------------------------------------------------------
# Spajanje rezultata iz dva prolaza - vidi objasnjenje na vrhu fajla.
# ---------------------------------------------------------------------------
def has_serbian_diacritics(text):
    return any(ch in SERBIAN_DIACRITICS for ch in text)


def merge_results(default_result, latin_result):
    """Vraca listu (box, text, score, source) - 'source' je 'default' ili
    'latin', samo radi lakseg pracenja/debagovanja u ispisu.

    NAPOMENA: pozivamo oba prolaza sa text_score=0.0 (vidi main()), pa se
    ovde NISTA ne filtrira po pouzdanosti pre spajanja - to sad radimo
    POSLE spajanja (u main()), na vec izabranom (spojenom) rezultatu.
    Da smo filtrirali PRE spajanja, prolaz koji je dao nizu pouzdanost za
    neki red (bez obzira koji) mogao bi da izgubi taj red, pa bi broj
    redova ispao razlicit izmedju dva prolaza - tacno ono sto nam se
    desilo u prvom testu."""
    default_lines = default_result or []
    latin_lines = latin_result or []

    if len(default_lines) != len(latin_lines):
        # I dalje moguce u retkim slucajevima (npr. ako se Det ipak nekim
        # cudom razlikuje) - bezbednije je da se oslonimo samo na
        # podrazumevani rezultat, nego da rizikujemo pogresno sparivanje
        # redova iz dva razlicita prolaza.
        print("(Napomena: broj prepoznatih redova se razlikuje izmedju dva prolaza - koristim samo podrazumevani rezultat.)")
        return [(box, text, score, "default") for box, text, score in default_lines]

    merged = []
    for (box, def_text, def_score), (_, lat_text, lat_score) in zip(default_lines, latin_lines):
        if has_serbian_diacritics(lat_text):
            merged.append((box, lat_text, lat_score, "latin"))
        else:
            merged.append((box, def_text, def_score, "default"))
    return merged


# ---------------------------------------------------------------------------
# Boja teksta po redu - identicno kao u ostalim test skriptovima.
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


def format_score(score):
    # RapidOCR vraca score kao tekst (str(rec[1]) u rapid_ocr_api.py).
    try:
        return f"{float(score):.2f}"
    except (TypeError, ValueError):
        return str(score)


def main():
    app = QApplication(sys.argv)

    patched_model_path = ensure_patched_latin_model()

    print()
    print("Otvori BitCraft, otvori chat (najbolje deo gde ima i engleskog i srpskog teksta).")
    print("Zatamnice se ekran - prevuci misem preko chat oblasti. ESC za otkazivanje.")

    selector = AreaSelector()
    if selector.exec() != QDialog.Accepted or selector.selected_rect is None:
        print("Selekcija otkazana.")
        return

    rect = selector.selected_rect
    if rect.width() < 5 or rect.height() < 5:
        print("Oblast je premala - pokusaj ponovo i povuci veci pravougaonik.")
        return

    x1, y1 = rect.x(), rect.y()
    width, height = rect.width(), rect.height()
    bbox = (x1, y1, x1 + width, y1 + height)

    screenshot = ImageGrab.grab(bbox=bbox, all_screens=True)
    big = screenshot.resize((width * UPSCALE_FACTOR, height * UPSCALE_FACTOR), Image.LANCZOS)
    big.save("chat_test_dual_big.png")
    big_arr = np.array(big.convert("RGB"))

    print()
    print("Ucitavam podrazumevani RapidOCR model...")
    engine_default = RapidOCR()

    print("Ucitavam 'latin' RapidOCR model...")
    engine_latin = RapidOCR(rec_model_path=patched_model_path)

    print()
    print("Prvi prolaz (podrazumevani model)...")
    # text_score=0.0 - namerno GASIMO filtriranje po pouzdanosti unutar
    # RapidOCR-a za oba prolaza (vidi objasnjenje u merge_results). Prag
    # primenjujemo sami, posle spajanja rezultata.
    default_result, _ = engine_default("chat_test_dual_big.png", text_score=0.0)

    print("Drugi prolaz ('latin' model)...")
    latin_result, _ = engine_latin("chat_test_dual_big.png", text_score=0.0)

    print("-----------------------------")

    if not default_result and not latin_result:
        print("Nista nije prepoznato.")
        return

    merged = merge_results(default_result, latin_result)

    for box, text, score, source in merged:
        try:
            if float(score) < TEXT_SCORE_THRESHOLD:
                continue
        except (TypeError, ValueError):
            pass
        color = get_line_color(big_arr, box)
        tag = "[latin]" if source == "latin" else "       "
        print(f"#{rgb_to_hex(color)} {tag} {text}   (score={format_score(score)})")


if __name__ == "__main__":
    main()
