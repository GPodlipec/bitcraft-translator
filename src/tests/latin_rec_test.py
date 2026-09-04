"""
Test skript: pokusaj da RapidOCR prepozna SRPSKA slova (SDJCCZ / sdjccz)
tako sto zamenimo SAMO model za prepoznavanje karaktera (Rec) sa
podrazumevanog kinesko-engleskog na "latin" model, koji prema zvanicnoj
PaddleOCR dokumentaciji pokriva i srpsku latinicu (kao i hrvatski,
poljski, madjarski, rumunski i jos desetak jezika sa tvoje liste).

Detekcija teksta (Det) i klasifikacija rotacije (Cls) OSTAJU podrazumevane
- one samo pronalaze GDE je tekst na slici, ne citaju karaktere, pa nema
razloga da ih menjamo.

VAZNA NAPOMENA (naucena iz prve verzije ovog skripta, koja je pukla sa
"AssertionError: character_dict_path should not be None"):

Citanjem stvarnog izvornog koda tvoje instalirane verzije paketa
(rapidocr_onnxruntime) u fajlu ch_ppocr_v3_rec/text_recognize.py, nasli
smo tacno ovo:

    if self.session.have_key():
        self.character_dict_path = self.session.get_character_list()
    else:
        self.character_dict_path = config.get('keys_path', None)

Znaci: podrazumevani model radi zato sto ima recnik karaktera UGRADJEN
direktno unutar .onnx fajla (kao ONNX metapodatak, kljuc "character").
Ako model taj metapodatak nema, trazi se u config['keys_path'] - ali smo
takodje (citanjem UpdateParameters klase) potvrdili da ova verzija paketa
NEMA nacin da se keys_path postavi preko RapidOCR(...) konstruktora.

Zato ovaj skript, umesto da trazi nepostojeci parametar, SAM ugradi
recnik karaktera u preuzeti "latin" model (isto onako kako je vec
ugradjen u podrazumevani model) - koristeci "onnx" biblioteku da dodamo
metapodatak. Posle toga, RapidOCR-u treba samo rec_model_path, bas kao
i za podrazumevani model.

Sta ovaj skript radi:
    1. Preuzima gotov "latin" rec model (rec.onnx) i njegov recnik
       karaktera (dict.txt) sa Hugging Face-a (repozitorijum
       "monkt/paddleocr-onnx").
    2. Ugradjuje sadrzaj dict.txt kao ONNX metapodatak (kljuc "character")
       u kopiju tog modela i cuva je lokalno (uradi se samo jednom).
    3. Otvara isti selektor oblasti kao i ostali test skriptovi.
    4. Pokrece RapidOCR sa rec_model_path podesenim na taj ugradjeni model.
    5. Ispisuje sta je prepoznato, da vidimo da li sada hvata SDJCCZ/sdjccz.

Pre pokretanja, u aktiviranom venv-u instaliraj jos dva paketa
(samo za preuzimanje modela i za dodavanje metapodataka u njega):
    pip install huggingface_hub onnx

Pa pokreni:
    python src/tests/latin_rec_test.py

Prvi put ce malo potrajati (preuzima ~7-8 MB model i ugradjuje recnik u
njega), sledeci put je vec sacuvano lokalno pa je trenutno.
"""

import os
import sys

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


def ensure_patched_latin_model():
    """Preuzima 'latin' model (ako vec nije preuzet/pripremljen) i u njega
    ugradjuje recnik karaktera kao ONNX metapodatak, da bi ga RapidOCR
    mogao koristiti bez ikakvog dodatnog parametra - vidi objasnjenje na
    vrhu fajla."""
    os.makedirs(MODELS_DIR, exist_ok=True)

    if os.path.exists(PATCHED_MODEL_PATH):
        print(f"Vec postoji spreman model: {PATCHED_MODEL_PATH}")
        return PATCHED_MODEL_PATH

    print("Preuzimam 'latin' model i recnik karaktera (prvi put moze potrajati)...")
    rec_path = hf_hub_download(repo_id=REPO_ID, filename=REC_MODEL_FILENAME)
    dict_path = hf_hub_download(repo_id=REPO_ID, filename=REC_DICT_FILENAME)
    print(f"Preuzet rec model: {rec_path}")
    print(f"Preuzet recnik karaktera: {dict_path}")

    print("Ugradjujem recnik karaktera u model kao ONNX metapodatak...")
    with open(dict_path, "r", encoding="utf-8") as fh:
        dict_text = fh.read()

    model = onnx.load(rec_path)
    meta = model.metadata_props.add()
    meta.key = "character"
    meta.value = dict_text
    onnx.save(model, PATCHED_MODEL_PATH)

    print(f"Spreman model (sacuvan lokalno, sledeci put se ne ponavlja): {PATCHED_MODEL_PATH}")
    return PATCHED_MODEL_PATH


# ---------------------------------------------------------------------------
# Boja teksta po redu - identicno kao u ocr_test.py / watcher_test.py.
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
    from collections import Counter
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

    patched_model_path = ensure_patched_latin_model()

    print()
    print("Otvori BitCraft, otvori chat (najbolje deo gde neko koristi SDJCCZ/sdjccz).")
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
    big.save("chat_test_latin_big.png")
    big_arr = np.array(big.convert("RGB"))

    print()
    print("Ucitavam RapidOCR sa 'latin' rec modelom (Det/Cls ostaju podrazumevani)...")
    engine = RapidOCR(rec_model_path=patched_model_path)

    result, elapse = engine("chat_test_latin_big.png")

    print("-----------------------------")
    if not result:
        print("Nista nije prepoznato.")
        return

    for box, text, score in result:
        color = get_line_color(big_arr, box)
        # RapidOCR vraca score kao tekst (str(rec[1]) u rapid_ocr_api.py),
        # ne kao broj - zato ga eksplicitno konvertujemo pre formatiranja.
        try:
            score_str = f"{float(score):.2f}"
        except (TypeError, ValueError):
            score_str = str(score)
        print(f"#{rgb_to_hex(color)}  {text}   (score={score_str})")


if __name__ == "__main__":
    main()
