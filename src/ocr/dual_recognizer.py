"""
DualLanguageOCR - RapidOCR pokrenut u DVA PROLAZA (podrazumevani model +
"latin" model), spojen u jedan poziv, da bismo dobili i dobru tacnost
engleskog teksta I podrsku za srpska slova (SDJCCZ/sdjccz), bez
kompromisa.

Ovaj modul je promovisan iz src/tests/dual_rec_test.py nakon sto je
pristup potvrdjen na stvarnim test podacima. Za istoriju/obrazlozenje
ZASTO je resenje bas ovakvo, pogledaj:
    - src/tests/latin_rec_test.py - zasto RapidOCR(rec_keys_path=...) NE
      radi u ovoj verziji paketa (nema takav parametar), i zasto umesto
      toga sami ugradjujemo recnik karaktera u model kao ONNX metapodatak.
    - src/tests/dual_rec_test.py - zasto se prosledjuje text_score=0.0 pri
      pozivu (da bi broj prepoznatih redova ostao isti u oba prolaza), i
      zasto se srpska slova biraju SAMO kad ih "latin" prolaz stvarno
      prepozna (da englesk tekst ne izgubi na tacnosti).

Upotreba:
    from ocr.dual_recognizer import DualLanguageOCR

    engine = DualLanguageOCR()
    result = engine.recognize("slika.png")  # lista (box, text, score) - isti oblik kao i RapidOCR(...) poziv
"""

import os

import onnx
from huggingface_hub import hf_hub_download
from rapidocr_onnxruntime import RapidOCR

REPO_ID = "monkt/paddleocr-onnx"
REC_MODEL_FILENAME = "languages/latin/rec.onnx"
REC_DICT_FILENAME = "languages/latin/dict.txt"

MODELS_DIR = os.path.join(os.path.dirname(__file__), "..", "ocr_models")
PATCHED_MODEL_PATH = os.path.join(MODELS_DIR, "latin_rec_with_dict.onnx")

SERBIAN_DIACRITICS = set("šđčćžŠĐČĆŽ")

DEFAULT_TEXT_SCORE_THRESHOLD = 0.5


def ensure_patched_latin_model():
    """Preuzima 'latin' model (ako vec nije preuzet/pripremljen) i u njega
    ugradjuje recnik karaktera kao ONNX metapodatak, da bi ga RapidOCR
    mogao koristiti bez ikakvog dodatnog parametra - ova (starija)
    verzija rapidocr_onnxruntime paketa nema nacin da se poseban recnik
    karaktera prosledi kroz konstruktor (videli smo to citajuci njen
    izvorni kod - vidi latin_rec_test.py za detalje)."""
    os.makedirs(MODELS_DIR, exist_ok=True)

    if os.path.exists(PATCHED_MODEL_PATH):
        return PATCHED_MODEL_PATH

    rec_path = hf_hub_download(repo_id=REPO_ID, filename=REC_MODEL_FILENAME)
    dict_path = hf_hub_download(repo_id=REPO_ID, filename=REC_DICT_FILENAME)

    with open(dict_path, "r", encoding="utf-8") as fh:
        dict_text = fh.read()

    model = onnx.load(rec_path)
    meta = model.metadata_props.add()
    meta.key = "character"
    meta.value = dict_text
    onnx.save(model, PATCHED_MODEL_PATH)

    return PATCHED_MODEL_PATH


def has_serbian_diacritics(text):
    return any(ch in SERBIAN_DIACRITICS for ch in text)


class DualLanguageOCR:
    """Pokrece RapidOCR u dva prolaza (podrazumevani + 'latin' model) i
    spaja rezultate red-po-red: srpska slova samo tamo gde 'latin' prolaz
    stvarno prepozna neko od njih, inace podrazumevani (tacniji na
    engleskom) rezultat. Vidi src/tests/dual_rec_test.py za obrazlozenje
    i validaciju ovog pristupa na stvarnim podacima iz igre."""

    def __init__(self, text_score_threshold=DEFAULT_TEXT_SCORE_THRESHOLD):
        self.text_score_threshold = text_score_threshold
        patched_model_path = ensure_patched_latin_model()
        self.engine_default = RapidOCR()
        self.engine_latin = RapidOCR(rec_model_path=patched_model_path)

    def recognize(self, image_path):
        """Vraca listu (box, text, score) - isti oblik kao i obican
        RapidOCR(...) poziv, da bi mogla da se koristi kao direktna
        zamena."""
        # text_score=0.0 - namerno gasimo filtriranje po pouzdanosti
        # unutar RapidOCR-a u OBA prolaza, da bi broj prepoznatih redova
        # ostao isti u oba prolaza (isti Det model, ista slika - vidi
        # dual_rec_test.py za objasnjenje zasto je ovo neophodno pre
        # spajanja). Prag primenjujemo sami, POSLE spajanja.
        default_result, _ = self.engine_default(image_path, text_score=0.0)
        latin_result, _ = self.engine_latin(image_path, text_score=0.0)

        merged = self._merge(default_result, latin_result)

        filtered = []
        for box, text, score in merged:
            try:
                if float(score) < self.text_score_threshold:
                    continue
            except (TypeError, ValueError):
                pass
            filtered.append((box, text, score))
        return filtered

    @staticmethod
    def _merge(default_result, latin_result):
        default_lines = default_result or []
        latin_lines = latin_result or []

        if len(default_lines) != len(latin_lines):
            # Retko, ali moguce (vidi dual_rec_test.py) - bezbednije je
            # da se oslonimo samo na podrazumevani rezultat, nego da
            # rizikujemo pogresno sparivanje redova iz dva prolaza.
            return list(default_lines)

        merged = []
        for (box, def_text, def_score), (_, lat_text, lat_score) in zip(default_lines, latin_lines):
            if has_serbian_diacritics(lat_text):
                merged.append((box, lat_text, lat_score))
            else:
                merged.append((box, def_text, def_score))
        return merged
