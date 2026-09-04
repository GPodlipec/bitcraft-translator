"""
MultiScriptOCR - RapidOCR pokrenut u TRI prolaza (podrazumevani model +
"latin" model za srpsku latinicu + "eslav" model za cirilicu), spojeno
u jedan poziv. Ovo PROSIRUJE DualLanguageOCR (src/ocr/dual_recognizer.py,
koji radi dva prolaza) sa JOS jednim prolazom - da bismo dobili citljivost
i za cirilicno pisanje (npr. ruski/ukrajinski igraci, ili srpski pisan
cirilicom), a da pritom NE izgubimo tacnost engleskog teksta niti srpske
latinicne dijakritike (š/đ/č/ć/ž) - isti princip kao i za latin prolaz,
samo prosiren za jos jedno pismo.

Promovisano direktno (bez src/tests/ prototipa) jer je princip vec
temeljno testiran za "latin" prolaz - vidi src/tests/latin_rec_test.py i
src/tests/dual_rec_test.py za punu istoriju/obrazlozenje mehanizma
(ONNX metadata patch, text_score=0.0 trik, itd.) koji se ovde samo
ponavlja za jos jedan model.

NAPOMENA O NAZIVU MODELA ZA CIRILICU - "eslav", NE "cyrillic": prva
verzija ovog fajla je pretpostavila da folder na HuggingFace-u za cirilicu
nosi naziv "cyrillic" (po analogiji sa "latin") - to se pokazalo POGRESNO
(korisnik je dobio 404 gresku pri pokusaju preuzimanja). Proverio sam
stvarnu listu foldera u repo-u monkt/paddleocr-onnx
(https://huggingface.co/monkt/paddleocr-onnx/tree/main/languages) i
folder se zove "eslav" (East Slavic - PaddleOCR-ova zvanicna grupa za
rusku/ukrajinsku/belorusku cirilicu, ista azbuka koja pokriva i vecinu
srpske cirilice). Sadrzaj foldera potvrdjen (rec.onnx + dict.txt
postoje). NAPOMENA: srpska cirilica ima par slova van standardne
ruske/ukrajinske azbuke (npr. Ђ/ђ, Љ/љ, Њ/њ, Ћ/ћ, Џ/џ) - "eslav" model
moze da ih ne prepozna savrseno tacno, ali bi trebalo da prepozna vecinu
teksta citljivo (to jos treba potvrditi na stvarnom testu).

Upotreba:
    from ocr.multi_recognizer import MultiScriptOCR

    engine = MultiScriptOCR()
    result = engine.recognize("slika.png")  # lista (box, text, score) - isti oblik kao RapidOCR(...) poziv
"""

import os

import onnx
from huggingface_hub import hf_hub_download
from rapidocr_onnxruntime import RapidOCR

REPO_ID = "monkt/paddleocr-onnx"
REC_FILENAME_TEMPLATE = "languages/{script}/rec.onnx"
DICT_FILENAME_TEMPLATE = "languages/{script}/dict.txt"


def _default_models_dir():
    """Gde se cuvaju preuzeti/zakrpljeni ONNX modeli - MORA biti
    TRAJNA (persistent) lokacija, NE putanja izracunata u odnosu na
    os.path.dirname(__file__).

    ZASTO JE OVO VAZNO (razlog zbog kog je ovo promenjeno pre pakovanja
    u standalone .exe preko PyInstaller-a): kad se aplikacija pokrece
    IZ IZVORNOG KODA, __file__ pokazuje na stvaran, trajan fajl na disku
    - stara putanja (pored src/ foldera) je radila. ALI u PyInstaller
    "onefile" .exe-u, __file__ pokazuje na PRIVREMENI (_MEIPASS) folder
    koji PyInstaller RASPAKUJE pri SVAKOM pokretanju i BRISE na izlazu -
    stara putanja bi znacila da se ogromni ONNX modeli (stotine MB,
    preuzimaju se sa HuggingFace-a) PONOVO preuzimaju i zakrpljuju PRI
    SVAKOM pojedinacnom pokretanju .exe-a, sto je i sporo i zahteva
    internet svaki put, umesto samo PRVI put.

    Koristimo %LOCALAPPDATA% (standardna Windows lokacija za
    po-korisnika trajne aplikacione podatke, van OneDrive-a - vidi i
    slicnu napomenu o OneDrive-u u gui/main_window.py::PollWorker) - ako
    iz nekog razloga nije postavljena (npr. pokretanje van Windows-a),
    bezbedno padamo nazad na stari nacin."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return os.path.join(local_app_data, "BitCraftTranslator", "ocr_models")
    return os.path.join(os.path.dirname(__file__), "..", "ocr_models")


MODELS_DIR = _default_models_dir()

SERBIAN_DIACRITICS = set("šđčćžŠĐČĆŽ")

# Cirilica - osnovni Unicode blok "Cyrillic" (U+0400-U+04FF) - pokriva
# srpsku, rusku, ukrajinsku cirilicu i slicno. Dovoljno siroko da
# prepozna "ima li ovaj red BAS cirilicnih slova", bez potrebe da znamo
# tacno koji jezik.
CYRILLIC_RANGE = (0x0400, 0x04FF)

# PODIGNUTO SA 0.5 NA 0.65 - NA OSNOVU STVARNIH PODATAKA (ne nagadjanja),
# vidi razgovor: korisnikov terminalski izvestaj sa privremenim
# score-dijagnostickim ispisom (gui/main_window.py::PollWorker.run, sada
# uklonjen posto je odradio svoj posao) pokazao je JASAN, SIROK razmak
# izmedju dva "klastera" vrednosti:
#   - SVI potvrdjeno iskrivljeni/besmisleni redovi ("пot m SоLo х",
#     "T oioc uou ub t T2ad7loлcl,1: лz1", "tzv. тnltsuiujtLipec]1",
#     "PROspEctIng" i slicno) imali su score izmedju ~0.50 i ~0.57
#   - SVI potvrdjeno ispravni, citljivi redovi (stvaran chat tekst) imali
#     su score ~0.81 i vise (vecina 0.85-0.97)
# Izmedju ta dva klastera (0.57 do 0.81) NIJE nadjen NIJEDAN red u tom
# izvestaju - 0.65 je bezbedno u sredini tog razmaka: dovoljno visoko da
# odbaci CEO poznati "garbage" klaster, dovoljno nisko da ne dodirne
# nijedan potvrdjen ispravan red. Ako se buduci test pokaze drugacije
# (npr. neki ispravan ali redak/tih red padne ispod 0.65), ovu vrednost
# treba ponovo prilagoditi na osnovu NOVIH stvarnih podataka, ne
# nagadjanjem.
DEFAULT_TEXT_SCORE_THRESHOLD = 0.65

# OGRANICENJE BROJA CPU NITI ZA ONNXRUNTIME (dodato posle stvarnog testa -
# korisnik je prijavio da IGRA POCINJE VIDNO DA KOCI dok je prevodilac
# pokrenut). Uzrok: SVAKI poziv MultiScriptOCR.recognize() dole pokrece
# CEO OCR (detekcija + klasifikacija + prepoznavanje) TRI PUTA UZASTOPNO
# (self.engine_default/engine_latin/engine_cyrillic - tri odvojene
# RapidOCR instance, svaka sa SVOJIM PUNIM pipeline-om), na uvecanoj
# (UPSCALE_FACTOR=3, vidi gui/main_window.py) slici - a rapidocr_onnxruntime
# SVOJU podrazumevanu vrednost (intra_op_num_threads=-1/inter_op_num_threads=-1,
# potvrdjeno u python/rapidocr_onnxruntime/config.yaml zvanicnog repoa)
# prevodi kao "onnxruntime nek sam odluci", sto na vecini masina znaci
# "koristi SVE dostupna fizicka jezgra" - to se onda TRI PUTA zaredom
# ponavlja pri svakom ciklusu (i JOS gusce pri pocetnom "dump-u" od
# nekoliko brzih uzastopnih prolaza - vidi INITIAL_DUMP_PASSES u
# gui/main_window.py), otimajuci CPU jezgra od same igre svaka
# POLL_INTERVAL_SECONDS (podrazumevano 3 sekunde) - odatle povremeno,
# ritmicno "kocenje" koje je korisnik primetio.
#
# Ovde OGRANICAVAMO svaku od tri RapidOCR instance na SVEGA NEKOLIKO niti
# (umesto "sve dostupno") - i dalje dovoljno da OCR zavrsi u razumnom
# vremenu, ali ostavlja dovoljno CPU jezgara slobodnih da igra i dalje
# glatko radi u pozadini. Podesavamo OBA parametra na isti nacin za svaki
# od tri prolaza (default/latin/cyrillic), jer sva tri INDEPENDENTNO
# pokrecu SVOJU kopiju iste "otmicarske" logike.
#
# NAPOMENA: ovo je JAVNI, DOKUMENTOVAN nacin podesavanja (RapidOCR(**kwargs)
# prosledjuje kwargs kroz UpdateParameters() u konfiguraciju - potvrdjeno u
# izvornom kodu zvanicnog RapidOCR repoa), NE nedokumentovan/privatan API -
# bezbedno je osloniti se na ovo.
#
# SPUSTENO SA 2 NA 1 (korisnikov izricit izbor, nastavak istrage laga u
# igri - vidi UPSCALE_FACTOR napomenu u gui/main_window.py): posle
# vracanja UPSCALE_FACTOR-a na 3 (zbog rizika po tacnost OCR-a), lag je
# ponovo postao "znacajnije primetan" na stvarnom testu - dokaz da je
# UPSCALE_FACTOR bio glavna poluga, ne OS prioritet/POLL_INTERVAL_SECONDS
# sami po sebi. DEFAULT_INTRA_OP_NUM_THREADS NE dira rezoluciju/kvalitet
# slike koju OCR vidi (za razliku od UPSCALE_FACTOR) - samo koliko CPU
# niti onnxruntime sme da koristi PO prolazu - pa spustanje ovog broja
# NEMA rizik po tacnost prepoznavanja, samo cini svaki od tri OCR prolaza
# malo sporijim (manje paralelizma unutar jednog prolaza) u zamenu za
# manje CPU jezgara "otetih" od igre u isto vreme. Ako sledeci stvaran
# test pokaze da OVO NIJE dovoljno, sledeca (vec ranije razmatrana, ali
# NAMERNO jos nedirana) poluga bi bila enable_cyrillic=False - ali TO je
# korisnikov raniji, izricit izbor (puna tacnost pre brzine, vidi
# napomenu uz self.enable_cyrillic ispod) i ne menja se bez novog,
# posebnog pitanja korisniku.
DEFAULT_INTRA_OP_NUM_THREADS = 1
DEFAULT_INTER_OP_NUM_THREADS = 1

# DELJENA DETEKCIJA - ISPROBANO, PA POVUCENO (VAZNO, procitaj pre nego
# sto ovo ponovo ukljucis): ideja ispod (_recognize_shared/_recognize_crops)
# JE stvarno smanjila kocenje igre na stvarnom testu, ALI je ISTI test
# pokazao ZNATNO VISE preskoka i vidno iskrivljenog teksta ("aolaiaiai
# iniasI al in t [ionrianrioi6ailTe7 oi1" i slicno) nego pre te izmene -
# najverovatnije neka suptilna posledica ponovnog koriscenja ISTOG
# img_crop_list-a/dt_boxes preko TRI RAZLICITE RapidOCR instance
# (filter_boxes_rec_by_score i ostale ovde koriscene metode NISU mogle
# unapred da se provere - njihov izvorni kod se nije mogao pouzdano naci
# online za korisnikovu TACNU instaliranu verziju paketa, samo imena/
# redosled poziva iz __call__, vidi diagnose_rapidocr.py). recognize()
# ISPOD se zato VRATIO na _recognize_full_triple (sporiji, ali potvrdjeno
# ispravan) - kod za "deljenu detekciju" je OSTAVLJEN u fajlu (moze da se
# ponovo pokusa kasnije, oprezno, uz bolju proveru), ali se TRENUTNO NE
# KORISTI. Puna prica ispod (i dalje tacna, opisuje KAKO bi radilo KAD BI
# se ponovo ukljucilo):
#
# self.engine_default/engine_latin/engine_cyrillic su TRI POTPUNO
# ODVOJENE RapidOCR instance - svaka radi SVOJU detekciju (gde se tekst
# nalazi na slici - najskuplji deo celog OCR-a), SVOJU klasifikaciju
# orijentacije, pa tek onda SVOJE prepoznavanje (koja slova su to). Ali
# detekcija (gde je tekst) i klasifikacija (kako je okrenut) NEMAJU VEZE
# sa time koji RECNIK/pismo prepoznavac koristi - sve tri instance
# koriste ISTI podrazumevani detekcioni i klasifikacioni model (SAMO je
# rec_model_path razlicit za latin/eslav, vidi __init__ iznad), pa ce na
# ISTOJ slici SVE TRI dati (do sitnog numerickog suma) ISTI rezultat
# detekcije/klasifikacije - raditi to TRI PUTA je cist gubitak CPU
# vremena, bas onaj deo pipeline-a koji je i najskuplji.
#
# POTVRDJENO NA STVARNOJ INSTALACIJI (korisnikov diagnose_rapidocr.py
# izlaz, ne pretpostavka) - tacna imena/redosled poziva unutar
# RapidOCR.__call__ u NJEGOVOJ instaliranoj verziji paketa:
#
#   dt_boxes, det_elapse = self.text_detector(img)      # detekcija
#   dt_boxes = self.sorted_boxes(dt_boxes)               # sortiranje
#   img_crop_list = self.get_crop_img_list(img, dt_boxes)  # isecanje
#   img_crop_list, _, cls_elapse = self.text_cls(img_crop_list)  # orijentacija
#   rec_res, rec_elapse = self.text_recognizer(img_crop_list)    # PREPOZNAVANJE
#   filter_boxes, filter_rec_res = self.filter_boxes_rec_by_score(dt_boxes, rec_res)
#
# _recognize_shared ispod PONAVLJA TACNO ovu istu logiku, ali SAMO JEDNOM
# za detekciju+sortiranje+isecanje+klasifikaciju (koriscenjem
# self.engine_default kao "sidra" - proizvoljan izbor, sve tri instance
# bi dale isti rezultat za ove korake), a POSLE toga zove SAMO
# text_recognizer (jeftiniji korak - radi na vec isecenim, malim
# komadima slike, ne na celoj uvecanoj slici) ZASEBNO za sva tri modela
# (default/latin/cyrillic) na ISTOM img_crop_list-u - to je jedini deo
# gde im se rezultati stvarno razlikuju.
#
# BEZBEDNOSNA MREZA: ako iz BILO KOG razloga (npr. korisnik kasnije
# nadogradi rapidocr_onnxruntime na verziju sa DRUGACIJOM unutrasnjom
# strukturom) ovaj "precica" put pukne (AttributeError/TypeError/itd.),
# _recognize_shared to hvata i recognize() se automatski vraca na STARI,
# potvrdjeno ispravan (samo sporiji) nacin - tri POTPUNO nezavisna,
# puna RapidOCR(...) poziva - umesto da OCR sasvim prestane da radi.


def ensure_patched_script_model(script_name):
    """Preuzima ONNX model za dato pismo ('latin', 'cyrillic', ...) sa
    HuggingFace repo-a (ako vec nije preuzet/pripremljen ranije - cuva se
    lokalno, preuzima se samo JEDNOM) i u njega ugradjuje recnik
    karaktera kao ONNX metapodatak - vidi src/tests/latin_rec_test.py za
    punu istoriju zasto je ovo potrebno (ova verzija
    rapidocr_onnxruntime nema nacin da se recnik prosledi kroz
    konstruktor)."""
    os.makedirs(MODELS_DIR, exist_ok=True)

    patched_model_path = os.path.join(MODELS_DIR, f"{script_name}_rec_with_dict.onnx")
    if os.path.exists(patched_model_path):
        return patched_model_path

    rec_path = hf_hub_download(repo_id=REPO_ID, filename=REC_FILENAME_TEMPLATE.format(script=script_name))
    dict_path = hf_hub_download(repo_id=REPO_ID, filename=DICT_FILENAME_TEMPLATE.format(script=script_name))

    with open(dict_path, "r", encoding="utf-8") as fh:
        dict_text = fh.read()

    model = onnx.load(rec_path)
    meta = model.metadata_props.add()
    meta.key = "character"
    meta.value = dict_text
    onnx.save(model, patched_model_path)

    return patched_model_path


def has_serbian_diacritics(text):
    return any(ch in SERBIAN_DIACRITICS for ch in text)


def has_cyrillic(text):
    low, high = CYRILLIC_RANGE
    return any(low <= ord(ch) <= high for ch in text)


class MultiScriptOCR:
    """Pokrece RapidOCR u TRI prolaza (podrazumevani + 'latin' +
    'eslav' [cirilica] model) i spaja rezultate red-po-red, po
    prioritetu:

        1. Ako cirilicni ('eslav') prolaz prepozna STVARNA cirilicna
           slova u tom redu - koristimo NJEGOV rezultat. Ovo je pouzdan
           signal: ni podrazumevani ni 'latin' model FIZICKI NE MOGU da
           proizvedu cirilicne Unicode znakove (nemaju ih u svom
           recniku), pa ako se cirilica pojavi u izlazu tog prolaza,
           znaci da je taj prolaz to STVARNO prepoznao (nije slucajnost).
        2. Inace, ako 'latin' prolaz prepozna srpska latinicna slova
           (šđčćž) - koristimo NJEGOV rezultat (isto obrazlozenje kao u
           DualLanguageOCR).
        3. Inace - podrazumevani (najtacniji na engleskom) rezultat.
    """

    def __init__(
        self,
        text_score_threshold=DEFAULT_TEXT_SCORE_THRESHOLD,
        intra_op_num_threads=DEFAULT_INTRA_OP_NUM_THREADS,
        inter_op_num_threads=DEFAULT_INTER_OP_NUM_THREADS,
        enable_cyrillic=True,
    ):
        self.text_score_threshold = text_score_threshold
        # enable_cyrillic=False - NOVA, OPCIONA brzinska mera (korisnik je
        # trazio dalje poboljsanje brzine POVRH kvaliteta - vidi razgovor).
        # Cirilicni ('eslav') prolaz je JEDNA OD TRI PUNE RapidOCR
        # instance koje recognize()/_recognize_full_triple pokrecu SVAKI
        # ciklus (vidi napomenu ispod) - za igraca/server na kom se
        # cirilica STVARNO NE pojavljuje (potvrdjeno u SVIM dosadasnjim
        # stvarnim terminalskim izvestajima ovog korisnika - nijedan
        # cirilicni chat red nije zabelezen), taj ceo trecina posla je
        # cist gubitak CPU vremena. Kad je enable_cyrillic=False:
        #   - NE preuzima se/zakrpi eslav model (brze pokretanje aplikacije,
        #     nema nepotrebnog HuggingFace preuzimanja)
        #   - NE pravi se treca RapidOCR instanca (self.engine_cyrillic
        #     ostaje None)
        #   - _recognize_full_triple NE poziva treci OCR prolaz uopste
        #     (vidi ispod) - stedi ~trecinu OCR vremena SVAKOG ciklusa
        # PODRAZUMEVANO OSTAJE UKLJUCENO (True) - niko ko se na ovo ne
        # osvrne ne primeti nikakvu promenu u ponasanju, isto kao i do
        # sada. Ovo je NAMERNO korisnikov IZBOR (vidi checkbox u
        # gui/main_window.py), NE automatska/nagadjana heuristika - da bi
        # svako ko OCEKUJE cirilicu (npr. drugi server/region) mogao
        # bezbedno da je ostavi ukljucenu.
        self.enable_cyrillic = enable_cyrillic
        latin_model_path = ensure_patched_script_model("latin")
        # intra_op_num_threads/inter_op_num_threads - vidi napomenu uz
        # DEFAULT_INTRA_OP_NUM_THREADS na vrhu fajla ZASTO (sprecava da
        # OCR zauzme SVA CPU jezgra i uspori samu igru). Prosledjujemo IH
        # SVA TRI PUTA - svaka RapidOCR instanca ima SVOJ, nezavisan
        # onnxruntime pipeline.
        self.engine_default = RapidOCR(
            intra_op_num_threads=intra_op_num_threads,
            inter_op_num_threads=inter_op_num_threads,
        )
        self.engine_latin = RapidOCR(
            rec_model_path=latin_model_path,
            intra_op_num_threads=intra_op_num_threads,
            inter_op_num_threads=inter_op_num_threads,
        )
        if self.enable_cyrillic:
            # "eslav" (East Slavic) je stvarni naziv foldera na
            # HuggingFace-u za cirilicni model - vidi napomenu na vrhu
            # fajla zasto NIJE "cyrillic" (prvobitna pogresna
            # pretpostavka).
            cyrillic_model_path = ensure_patched_script_model("eslav")
            self.engine_cyrillic = RapidOCR(
                rec_model_path=cyrillic_model_path,
                intra_op_num_threads=intra_op_num_threads,
                inter_op_num_threads=inter_op_num_threads,
            )
        else:
            self.engine_cyrillic = None

    def recognize(self, image_path):
        """Vraca listu (box, text, score) - isti oblik kao i obican
        RapidOCR(...) poziv, da bi mogla da se koristi kao direktna
        zamena.

        VRACENO NA _recognize_full_triple (VAZNO - vidi "DELJENA
        DETEKCIJA - POVUCENO POSLE STVARNOG TESTA" iznad _recognize_shared
        ispod za punu prica): "deljena detekcija" (_recognize_shared) JESTE
        smanjila kocenje igre, ALI je stvaran test pokazao ZNATNO VISE
        preskoka i iskrivljenog teksta nego pre - verovatno neka suptilna
        interakcija u ponovnom koriscenju ISTOG img_crop_list-a/dt_boxes
        preko TRI RAZLICITE RapidOCR instance koju nisam mogao potpuno da
        potvrdim (filter_boxes_rec_by_score i drugi koriscen metod nisu
        bili dostupni da se provere unapred). Tacnost prevoda je bitnija
        od CPU opterecenja - vracamo se na sporiji, ali POTVRDJENO ispravan
        nacin, dok se "deljena detekcija" NE ostavlja aktivna."""
        default_result, latin_result, cyrillic_result = self._recognize_full_triple(image_path)

        merged = self._merge(default_result, latin_result, cyrillic_result)

        filtered = []
        for box, text, score in merged:
            try:
                if float(score) < self.text_score_threshold:
                    # DIJAGNOSTIKA, TRECI KRUG (UKLONJENA - korisnikov
                    # terminalski izvestaj: ova dijagnostika je vec odavno
                    # odgovorila na pocetno pitanje "zasto se kratke poruke
                    # preskacu" - dosledno pokazuje da je posredi obican
                    # pozadinski UI sum (tooltip-ovi, brojevi u craft
                    # prozorcicima i slicno), NE prava chat poruka koja
                    # slucajno ima nizak skor. Sad samo puni terminal (na
                    # desetine linija po ciklusu) bez ikakve nove
                    # informacije - vidi napomena uz "granicni"/"pozicija
                    # PRIHVACENO"/"stari odjek" ispise u main_window.py i
                    # utils/chat_processing.py za isto ciscenje, isti
                    # razlog. Logika odbacivanja OSTAJE NEPROMENJENA - samo
                    # ispis je uklonjen.
                    continue
            except (TypeError, ValueError):
                pass
            filtered.append((box, text, score))
        return filtered

    def _recognize_full_triple(self, image_path):
        """STARI nacin - tri POTPUNO nezavisna, puna RapidOCR poziva
        (svaki radi SVOJU detekciju + klasifikaciju + prepoznavanje).
        Cuvamo ovo kao bezbednosnu mrezu - vidi poziv u recognize()."""
        # text_score=0.0 u sva tri prolaza - da broj prepoznatih redova
        # ostane isti u sva tri prolaza, radi sigurnog sparivanja po
        # indeksu u _merge. Prag primenjujemo sami, POSLE spajanja
        # (recognize() iznad).
        default_result, _ = self.engine_default(image_path, text_score=0.0)
        latin_result, _ = self.engine_latin(image_path, text_score=0.0)
        if self.enable_cyrillic:
            cyrillic_result, _ = self.engine_cyrillic(image_path, text_score=0.0)
        else:
            # Cirilicni prolaz je iskljucen (vidi enable_cyrillic u
            # __init__) - PRESKACEMO GA U POTPUNOSTI (nema treceg
            # RapidOCR poziva uopste, ne samo "prazan rezultat posle
            # poziva"). Pravimo "prazan" placeholder ISTE DUZINE kao
            # default_result (potreban za sigurno sparivanje po indeksu u
            # _merge - vidi tamo) sa praznim tekstom - has_cyrillic("")
            # je uvek False, pa _merge ispravno "propada" na latin/default
            # granu za SVAKI red, isto kao da je pravi cirilicni prolaz
            # jednostavno nista cirilicno prepoznao.
            cyrillic_result = [(box, "", 0.0) for box, _text, _score in (default_result or [])]
        return default_result, latin_result, cyrillic_result

    def _recognize_shared(self, image_path):
        """NOVI, brzi nacin - vidi punu prica uz "DELJENA DETEKCIJA" na
        vrhu fajla. Detekcija + sortiranje + isecanje + klasifikacija
        orijentacije rade se SAMO JEDNOM (koriscenjem self.engine_default
        kao "sidra"), prepoznavanje (jedini korak koji se STVARNO
        razlikuje po modelu) i dalje radi TRI PUTA, ali sada na vec
        isecenim, malim komadima slike - mnogo jeftinije od detekcije na
        celoj (uvecanoj) slici.

        Moze da baci BILO KOJI izuzetak (AttributeError ako se imena
        promene u buducoj verziji paketa, itd.) - namerno NIJE uhvacen
        OVDE, hvata ga pozivalac (recognize()) koji ima bezbednosnu
        mrezu (_recognize_full_triple)."""
        anchor = self.engine_default

        img = anchor.load_img(image_path)
        h, w = img.shape[:2]

        if anchor.width_height_ratio == -1:
            use_limit_ratio = False
        else:
            use_limit_ratio = w / h > anchor.width_height_ratio

        if not anchor.use_text_det or h <= anchor.min_height or use_limit_ratio:
            dt_boxes, img_crop_list = anchor.get_boxes_img_without_det(img, h, w)
        else:
            dt_boxes, _det_elapse = anchor.text_detector(img)
            if dt_boxes is None or len(dt_boxes) < 1:
                return None, None, None
            dt_boxes = anchor.sorted_boxes(dt_boxes)
            img_crop_list = anchor.get_crop_img_list(img, dt_boxes)

        if anchor.use_angle_cls:
            img_crop_list, _cls_res, _cls_elapse = anchor.text_cls(img_crop_list)

        default_result = self._recognize_crops(self.engine_default, dt_boxes, img_crop_list)
        latin_result = self._recognize_crops(self.engine_latin, dt_boxes, img_crop_list)
        cyrillic_result = self._recognize_crops(self.engine_cyrillic, dt_boxes, img_crop_list)

        return default_result, latin_result, cyrillic_result

    @staticmethod
    def _recognize_crops(engine, dt_boxes, img_crop_list):
        """Pokrece SAMO prepoznavanje (ne detekciju/klasifikaciju - vec
        uradjeno JEDNOM u _recognize_shared) datim engine-om na vec
        isecenim komadima slike - vraca istu listu [box, text, score]
        strukturu kakvu bi vratio obican RapidOCR(...) poziv, da bi
        _merge (nepromenjen) mogao da je obradi na isti nacin kao i
        pre ove izmene."""
        rec_res, _rec_elapse = engine.text_recognizer(img_crop_list)
        # text_score=0.0 - isti razlog kao i u _recognize_full_triple
        # (ne filtriramo ovde, radimo to sami POSLE spajanja u recognize()).
        engine.text_score = 0.0
        filter_boxes, filter_rec_res = engine.filter_boxes_rec_by_score(dt_boxes, rec_res)
        return [
            (dt.tolist(), rec[0], str(rec[1]))
            for dt, rec in zip(filter_boxes, filter_rec_res)
        ]

    @staticmethod
    def _merge(default_result, latin_result, cyrillic_result):
        default_lines = default_result or []
        latin_lines = latin_result or []
        cyrillic_lines = cyrillic_result or []

        if not (len(default_lines) == len(latin_lines) == len(cyrillic_lines)):
            # Retko, ali moguce (vidi dual_rec_test.py) - bezbednije je
            # da se oslonimo SAMO na podrazumevani rezultat, nego da
            # rizikujemo pogresno sparivanje redova iz tri razlicita
            # prolaza.
            return list(default_lines)

        merged = []
        for (box, def_text, def_score), (_, lat_text, lat_score), (_, cyr_text, cyr_score) in zip(
            default_lines, latin_lines, cyrillic_lines
        ):
            if has_cyrillic(cyr_text):
                merged.append((box, cyr_text, cyr_score))
            elif has_serbian_diacritics(lat_text):
                merged.append((box, lat_text, lat_score))
            else:
                merged.append((box, def_text, def_score))
        return merged
